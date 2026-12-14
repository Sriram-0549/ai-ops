from datetime import datetime, timezone

from httpx import AsyncClient

from app.db.session import get_db_session
from app.modules.executions.adapter import AdapterExecutionResult, AdapterVerificationResult
from app.modules.executions.service import ExecutionService


async def _reg(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123"},
    )
    assert res.status_code == 201, res.text
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class _FailingAdapter:
    mode = "mock"

    async def execute(self, action_name: str, parameters: dict) -> AdapterExecutionResult:
        return AdapterExecutionResult(
            accepted=True,
            started=True,
            completed=False,
            output_summary="",
            error=f"Simulated adapter failure for {action_name}",
        )

    async def verify(self, action_name: str, parameters: dict) -> AdapterVerificationResult:
        return AdapterVerificationResult(verified=False, summary="Not verified", details={})


async def test_phase18_deployments_and_operations_governance_and_lifecycle(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    app, _settings = test_app

    owner = await _reg(client, "p18-owner@nexus.dev", "P18 Owner")
    operator = await _reg(client, "p18-op@nexus.dev", "P18 Operator")
    viewer = await _reg(client, "p18-viewer@nexus.dev", "P18 Viewer")
    stranger = await _reg(client, "p18-stranger@nexus.dev", "P18 Stranger")

    owner_h = _auth(owner["access_token"])
    op_h = _auth(operator["access_token"])
    viewer_h = _auth(viewer["access_token"])
    stranger_h = _auth(stranger["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "P18 WS"})).json()
    ws_id = ws["id"]
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Velora Target", "primary_namespace": "app-prod"},
        )
    ).json()
    proj_id = proj["id"]

    other_proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Empty Project", "primary_namespace": "other"},
        )
    ).json()
    other_proj_id = other_proj["id"]

    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "p18-op@nexus.dev", "role_slug": "operator"},
    )
    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "p18-viewer@nexus.dev", "role_slug": "viewer"},
    )

    # 1. No connection: overview shows no_connection, operations rejected (409)
    dep_no_conn = await client.get(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/overview",
        headers=viewer_h,
    )
    assert dep_no_conn.status_code == 200
    assert dep_no_conn.json()["connection_state"] == "no_connection"

    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/deploy",
            headers=op_h,
            json={
                "namespace": "app-prod",
                "deployment": "web-api",
                "image": "ghcr.io/nexus/web-api",
                "tag": "v1.2.0",
                "rationale": "Should fail without connection",
            },
        )
    ).status_code == 409

    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/operations/scale",
            headers=op_h,
            json={
                "namespace": "app-prod",
                "deployment": "web-api",
                "replicas": 3,
                "rationale": "Should fail without connection",
            },
        )
    ).status_code == 409

    # 2. Cross-tenant / wrong workspace isolation
    assert (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/overview",
            headers=stranger_h,
        )
    ).status_code == 403
    assert (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/operations/overview",
            headers=stranger_h,
        )
    ).status_code == 403

    # 3. Register connector (pending -> unavailable state)
    conn = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors",
            headers=owner_h,
            json={
                "name": "p18-k8s",
                "connector_type": "kubernetes",
                "allowed_namespaces": ["app-prod"],
                "capabilities": ["pods.read", "deployments.read"],
            },
        )
    ).json()
    conn_id = conn["connector"]["id"]

    dep_unavail = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/overview",
            headers=viewer_h,
        )
    ).json()
    assert dep_unavail["connection_state"] == "unavailable"

    # 4. Enroll & heartbeat -> ready; push inventory Deployment
    enroll = (
        await client.post(
            "/api/v1/connectors/enroll",
            json={"bootstrap_token": conn["bootstrap_token"], "agent_version": "0.1.0"},
        )
    ).json()
    conn_h = {
        "Authorization": f"Bearer {enroll['access_token']}",
        "X-Connector-Id": conn_id,
    }
    hb = await client.post(
        "/api/v1/connectors/heartbeat",
        headers=conn_h,
        json={
            "project_id": proj_id,
            "agent_version": "0.1.0",
            "status": "connected",
            "nonce": "p18-hb-1",
        },
    )
    assert hb.status_code == 200

    now = datetime.now(timezone.utc).isoformat()
    inv = await client.post(
        "/api/v1/connectors/inventory",
        headers=conn_h,
        json={
            "source": "kubernetes",
            "connector_id": conn_id,
            "project_id": proj_id,
            "collected_at": now,
            "discovery_status": "collected",
            "deployments": [
                {
                    "name": "web-api",
                    "namespace": "app-prod",
                    "replicas": 2,
                    "ready_replicas": 2,
                    "available_replicas": 2,
                    "image": "ghcr.io/nexus/web-api:v1.1.0",
                    "revision": 4,
                    "strategy": "RollingUpdate",
                }
            ],
        },
    )
    assert inv.status_code == 200, inv.text

    # Wrong project still shows no_connection even though proj_id is connected
    other_ov = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{other_proj_id}/operations/overview",
            headers=viewer_h,
        )
    ).json()
    assert other_ov["connection_state"] == "no_connection"

    # Valid connection overview
    dep_ready = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/overview",
            headers=viewer_h,
        )
    ).json()
    assert dep_ready["connection_state"] == "ready"
    assert dep_ready["provider"] == "kubernetes"
    assert len(dep_ready["workloads"]) == 1
    assert dep_ready["workloads"][0]["image"] == "ghcr.io/nexus/web-api"
    assert dep_ready["workloads"][0]["tag"] == "v1.1.0"

    # 5. Unauthorized operation (viewer -> 403)
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/deploy",
            headers=viewer_h,
            json={
                "namespace": "app-prod",
                "deployment": "web-api",
                "image": "ghcr.io/nexus/web-api",
                "tag": "v1.2.0",
                "rationale": "Viewer cannot deploy",
            },
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/operations/scale",
            headers=viewer_h,
            json={
                "namespace": "app-prod",
                "deployment": "web-api",
                "replicas": 4,
                "rationale": "Viewer cannot scale",
            },
        )
    ).status_code == 403

    # 6. Approval required + Successful mock deployment
    deploy_sub = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/deploy",
        headers=op_h,
        json={
            "namespace": "app-prod",
            "deployment": "web-api",
            "image": "ghcr.io/nexus/web-api",
            "tag": "v1.2.0",
            "rationale": "Release v1.2.0",
        },
    )
    assert deploy_sub.status_code == 201, deploy_sub.text
    deploy_app_id = deploy_sub.json()["approval_request"]["id"]
    assert deploy_sub.json()["approval_request"]["status"] == "pending"

    # Self-approval blocked
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{deploy_app_id}/approve",
            headers=op_h,
            json={"comment": "self"},
        )
    ).status_code == 403

    # Owner approves -> Operator executes via MockExecutionAdapter
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{deploy_app_id}/approve",
            headers=owner_h,
            json={"comment": "Approved v1.2.0"},
        )
    ).status_code == 200
    deploy_exec = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/executions",
        headers=op_h,
        json={"approval_request_id": deploy_app_id},
    )
    assert deploy_exec.status_code == 201, deploy_exec.text
    assert deploy_exec.json()["status"] == "succeeded"
    assert deploy_exec.json()["adapter_mode"] == "mock"

    # 7. Mock rollback
    rb_sub = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/rollback",
        headers=op_h,
        json={
            "namespace": "app-prod",
            "deployment": "web-api",
            "revision": 4,
            "rationale": "Rollback to revision 4",
        },
    )
    assert rb_sub.status_code == 201
    rb_app_id = rb_sub.json()["approval_request"]["id"]
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{rb_app_id}/approve",
            headers=owner_h,
            json={"comment": "Approved rollback"},
        )
    ).status_code == 200
    rb_exec = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/executions",
        headers=op_h,
        json={"approval_request_id": rb_app_id},
    )
    assert rb_exec.status_code == 201
    assert rb_exec.json()["status"] == "succeeded"

    # 8. Mock scaling
    scale_sub = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/operations/scale",
        headers=op_h,
        json={
            "namespace": "app-prod",
            "deployment": "web-api",
            "replicas": 4,
            "rationale": "Scale up for peak load",
        },
    )
    assert scale_sub.status_code == 201
    scale_app_id = scale_sub.json()["approval_request"]["id"]
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{scale_app_id}/approve",
            headers=owner_h,
            json={"comment": "Approved scale"},
        )
    ).status_code == 200
    scale_exec = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/executions",
        headers=op_h,
        json={"approval_request_id": scale_app_id},
    )
    assert scale_exec.status_code == 201
    assert scale_exec.json()["status"] == "succeeded"

    # 9. Execution failure via failing adapter -> recorded in operations history
    restart_sub = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/operations/restart",
        headers=op_h,
        json={
            "resource_kind": "Deployment",
            "namespace": "app-prod",
            "name": "web-api",
            "rationale": "Restart after config update",
        },
    )
    assert restart_sub.status_code == 201
    restart_app_id = restart_sub.json()["approval_request"]["id"]
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{restart_app_id}/approve",
            headers=owner_h,
            json={"comment": "Approved restart"},
        )
    ).status_code == 200

    override_db = app.dependency_overrides[get_db_session]
    async for db_sess in override_db():
        import uuid

        fail_svc = ExecutionService(
            db_sess,
            uuid.UUID(ws_id),
            adapter=_FailingAdapter(),
        )
        from app.modules.executions.schemas import ExecutionTriggerRequest

        failed_job = await fail_svc.trigger_execution(
            project_id=uuid.UUID(proj_id),
            payload=ExecutionTriggerRequest(approval_request_id=uuid.UUID(restart_app_id)),
            actor_user_id=uuid.UUID(operator["user"]["id"]),
            actor_permissions={"executions.run"},
        )
        assert failed_job.status == "failed"
        break

    # Verify history & audit trail
    dep_hist = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/overview",
            headers=viewer_h,
        )
    ).json()["history"]
    assert len(dep_hist) >= 2
    assert any(
        h["action_name"] == "k8s.deploy_version"
        and h["requested_by"]
        and h["approved_by"]
        and h["executed_by"]
        for h in dep_hist
    )

    ops_hist = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/operations/overview",
            headers=viewer_h,
        )
    ).json()["history"]
    assert any(
        h["action_name"] == "k8s.scale_deployment" and h["status"] == "succeeded"
        for h in ops_hist
    )
    assert any(
        h["action_name"] == "k8s.rollout_restart" and h["status"] == "failed"
        for h in ops_hist
    )

    audits = (
        await client.get(f"/api/v1/workspaces/{ws_id}/audit", headers=owner_h)
    ).json()["items"]
    event_types = {a["event_type"] for a in audits}
    assert "deployments.deploy_requested" in event_types
    assert "deployments.rollback_requested" in event_types
    assert "operations.scale_requested" in event_types

    # 10. Revoked connection disables operations immediately
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{conn_id}/revoke",
            headers=owner_h,
        )
    ).status_code == 200

    dep_revoked = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/overview",
            headers=viewer_h,
        )
    ).json()
    assert dep_revoked["connection_state"] == "revoked"
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/deployments/deploy",
            headers=op_h,
            json={
                "namespace": "app-prod",
                "deployment": "web-api",
                "image": "ghcr.io/nexus/web-api",
                "tag": "v1.3.0",
                "rationale": "Must fail when revoked",
            },
        )
    ).status_code == 409
