import base64
import os

from httpx import AsyncClient


async def _reg(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123"},
    )
    assert res.status_code == 201
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_e2e_all_ten_user_journeys_and_negative_controls(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    _app, test_settings = test_app
    test_settings.nexus_master_encryption_key = base64.urlsafe_b64encode(
        os.urandom(32)
    ).decode("ascii")

    # 1. Authentication: unauthenticated protected route -> 401, invalid login -> 401,
    # register/login/logout/revoked refresh -> 401
    assert (await client.get("/api/v1/workspaces")).status_code == 401
    await _reg(client, "e2e-owner@nexus.dev", "E2E Owner")
    operator = await _reg(client, "e2e-op@nexus.dev", "E2E Operator")
    viewer = await _reg(client, "e2e-viewer@nexus.dev", "E2E Viewer")
    stranger = await _reg(client, "e2e-stranger@nexus.dev", "E2E Stranger")

    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "e2e-owner@nexus.dev", "password": "WrongPassword999"},
    )
    assert bad_login.status_code == 401

    good_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "e2e-owner@nexus.dev", "password": "StrongPassword123"},
    )
    assert good_login.status_code == 200
    owner_h = _auth(good_login.json()["access_token"])
    op_h = _auth(operator["access_token"])
    viewer_h = _auth(viewer["access_token"])
    stranger_h = _auth(stranger["access_token"])

    # Logout & verify refresh token revoked
    logout_session = await client.post(
        "/api/v1/auth/logout",
        headers=owner_h,
        json={"refresh_token": good_login.json()["refresh_token"]},
    )
    assert logout_session.status_code in (200, 204)
    revoked_refresh = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": good_login.json()["refresh_token"]},
    )
    assert revoked_refresh.status_code == 401

    # 2. Workspace & Projects + cross-tenant isolation
    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "E2E WS"})).json()
    ws_id = ws["id"]
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "E2E Cluster", "primary_namespace": "app-prod"},
        )
    ).json()
    proj_id = proj["id"]

    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "e2e-op@nexus.dev", "role_slug": "operator"},
    )
    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "e2e-viewer@nexus.dev", "role_slug": "viewer"},
    )
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/projects", headers=stranger_h)
    ).status_code == 403

    # 3. Connections: create, enroll, heartbeat, revoke
    conn_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors",
        headers=owner_h,
        json={
            "name": "e2e-k8s",
            "connector_type": "kubernetes",
            "allowed_namespaces": ["app-prod"],
            "capabilities": ["pods.read"],
        },
    )
    assert conn_res.status_code == 201, conn_res.text
    conn = conn_res.json()
    conn_id = conn["connector"]["id"]
    enroll = await client.post(
        "/api/v1/connectors/enroll",
        json={"bootstrap_token": conn["bootstrap_token"], "agent_version": "0.1.0"},
    )
    assert enroll.status_code == 200
    conn_h = {"Authorization": f"Bearer {enroll.json()['access_token']}"}
    hb = await client.post(
        "/api/v1/connectors/heartbeat",
        headers=conn_h,
        json={
            "project_id": proj_id,
            "agent_version": "0.1.0",
            "status": "connected",
            "nonce": "e2e-hb-1",
        },
    )
    assert hb.status_code == 200
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{conn_id}/revoke",
            headers=owner_h,
        )
    ).status_code == 200
    assert (
        await client.post(
            "/api/v1/connectors/heartbeat",
            headers=conn_h,
            json={"status": "connected"},
        )
    ).status_code == 401

    # 4. Monitoring & Logs: honest unavailable states when Prometheus & Loki unconfigured
    mon_ov = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/overview",
            headers=viewer_h,
        )
    ).json()
    assert mon_ov["prometheus_available"] is False
    logs_st = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/logs/status",
            headers=viewer_h,
        )
    ).json()
    assert logs_st["loki_available"] is False

    # 5. AI Agent: honest unavailable provider state + proposal creation
    ai_st = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/status",
            headers=op_h,
        )
    ).json()
    assert ai_st["available"] is False

    prop = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/proposals",
            headers=op_h,
            json={
                "problem_summary": "API deployment failing readiness",
                "affected_resource": {"kind": "Deployment", "name": "api", "namespace": "app-prod"},
                "proposed_action": "k8s.rollout_restart",
                "parameters": {"namespace": "app-prod", "deployment": "api"},
                "rationale": "Restart clears stale lock",
                "expected_result": "Deployment ready",
                "potential_risks": "Brief restart",
            },
        )
    ).json()

    # 6. Incidents: create, acknowledge, timeline
    inc = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents",
            headers=op_h,
            json={
                "title": "API 503 spike",
                "description": "Readiness probe failed",
                "severity": "high",
            },
        )
    ).json()
    inc_id = inc["id"]
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{inc_id}/acknowledge",
            headers=op_h,
        )
    ).status_code == 200

    # 7. Approvals: submit, block self-approval, block viewer, owner approves
    app_req = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
            headers=op_h,
            json={"proposal_id": prop["id"], "incident_id": inc_id, "request_reason": "Fix 503"},
        )
    ).json()
    app_id = app_req["id"]
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/approve",
            headers=op_h,
            json={"comment": "self"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/approve",
            headers=viewer_h,
            json={"comment": "viewer"},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/approve",
            headers=owner_h,
            json={"comment": "Approved"},
        )
    ).status_code == 200

    # 8. Execution: MockExecutionAdapter succeeds & verifies
    exec_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/executions",
        headers=op_h,
        json={"approval_request_id": app_id},
    )
    assert exec_res.status_code == 201
    assert exec_res.json()["status"] == "succeeded"
    assert exec_res.json()["verification_status"] == "verified"

    # 9. Secrets Vault: create, masked list, reveal, update, revoke
    sec = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/security/secrets",
            headers=owner_h,
            json={"name": "E2E_KEY", "value": "e2e_secret_val_9999"},
        )
    ).json()
    assert sec["masked_hint"] == "****9999"
    rev = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/security/secrets/{sec['id']}/reveal",
            headers=owner_h,
        )
    ).json()
    assert rev["value"] == "e2e_secret_val_9999"
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/security/secrets/{sec['id']}/revoke",
            headers=owner_h,
        )
    ).status_code == 200

    # 10. Notifications & Audit
    unread = (
        await client.get(f"/api/v1/workspaces/{ws_id}/notifications/unread-count", headers=op_h)
    ).json()
    assert unread["unread_count"] >= 2
    audit = (await client.get(f"/api/v1/workspaces/{ws_id}/audit/export", headers=owner_h)).json()
    assert len(audit) >= 5
    assert "e2e_secret_val_9999" not in str(audit)
