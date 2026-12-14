import asyncio
import uuid
from datetime import timedelta

from httpx import AsyncClient
from sqlalchemy import func, select

from app.db.base import utcnow
from app.db.session import get_db_session
from app.modules.ai_agent.models import RemediationProposal
from app.modules.approvals.models import ApprovalDecision, ApprovalRequest
from app.modules.executions.adapter import (
    AdapterExecutionResult,
    AdapterVerificationResult,
)
from app.modules.executions.models import ExecutionAuditEvent, ExecutionJob
from app.modules.executions.router import get_execution_adapter


async def _reg(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123"},
    )
    assert res.status_code == 201
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create_and_approve(
    client: AsyncClient,
    *,
    ws_id: str,
    proj_id: str,
    requester_h: dict[str, str],
    approver_h: dict[str, str],
    action: str = "k8s.rollout_restart",
    parameters: dict | None = None,
    affected_resource: dict | None = None,
    incident_id: str | None = None,
    approve: bool = True,
) -> tuple[str, str]:
    prop_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/proposals",
        headers=requester_h,
        json={
            "problem_summary": "API deployment unhealthy",
            "affected_resource": affected_resource
            or {"kind": "Deployment", "name": "api", "namespace": "app-prod"},
            "proposed_action": action,
            "parameters": parameters or {"namespace": "app-prod", "deployment": "api"},
            "rationale": "Restart clears deadlock",
            "expected_result": "Pods become ready",
            "potential_risks": "Brief restart",
            "required_permission": "approvals.decide",
        },
    )
    assert prop_res.status_code == 201
    prop_id = prop_res.json()["id"]

    req_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
        headers=requester_h,
        json={
            "proposal_id": prop_id,
            "incident_id": incident_id,
            "request_reason": "Execute approved fix",
        },
    )
    assert req_res.status_code == 201
    app_id = req_res.json()["id"]

    if approve:
        dec_res = await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/approve",
            headers=approver_h,
            json={"comment": "Approved for Phase 10"},
        )
        assert dec_res.status_code == 200
    return prop_id, app_id


async def test_execution_engine_authorization_safety_and_verification(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    app, _ = test_app
    owner = await _reg(client, "ex-owner@nexus.dev", "Owner")
    operator = await _reg(client, "ex-op@nexus.dev", "Operator")
    viewer = await _reg(client, "ex-viewer@nexus.dev", "Viewer")
    stranger = await _reg(client, "ex-stranger@nexus.dev", "Stranger")

    owner_h = _auth(owner["access_token"])
    op_h = _auth(operator["access_token"])
    viewer_h = _auth(viewer["access_token"])
    stranger_h = _auth(stranger["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "Exec WS"})).json()
    ws_id = ws["id"]
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Prod", "primary_namespace": "app-prod"},
        )
    ).json()
    proj_id = proj["id"]
    proj2 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Staging", "primary_namespace": "app-staging"},
        )
    ).json()

    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "ex-op@nexus.dev", "role_slug": "operator"},
    )
    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "ex-viewer@nexus.dev", "role_slug": "viewer"},
    )

    inc = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents",
            headers=op_h,
            json={"title": "API down", "description": "CrashLoopBackOff", "severity": "high"},
        )
    ).json()

    db_override = app.dependency_overrides[get_db_session]
    base_url = f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/executions"

    # 1. Execution without approval -> 404
    r_missing = await client.post(
        base_url, headers=owner_h, json={"approval_request_id": str(uuid.uuid4())}
    )
    assert r_missing.status_code == 404

    # 2. Pending approval -> 409
    _, pending_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=False
    )
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": pending_id})
    ).status_code == 409

    # 3. Rejected approval -> 409
    _, rej_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=False
    )
    await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{rej_id}/reject",
        headers=owner_h,
        json={"comment": "Rejected"},
    )
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": rej_id})
    ).status_code == 409

    # 5. Cancelled approval -> 409
    _, canc_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=False
    )
    await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{canc_id}/cancel",
        headers=op_h,
        json={"reason": "Cancelled"},
    )
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": canc_id})
    ).status_code == 409

    # 4. Expired approval -> 409
    _, exp_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=True
    )
    async for db in db_override():
        row = (
            await db.execute(select(ApprovalRequest).where(ApprovalRequest.id == uuid.UUID(exp_id)))
        ).scalar_one()
        row.expires_at = utcnow() - timedelta(minutes=2)
        await db.commit()
        break
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": exp_id})
    ).status_code == 409

    # 6. Tampered snapshot -> 409
    _, tamp_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=True
    )
    async for db in db_override():
        row = (
            await db.execute(
                select(ApprovalRequest).where(ApprovalRequest.id == uuid.UUID(tamp_id))
            )
        ).scalar_one()
        snap = dict(row.proposal_snapshot_json)
        snap["proposed_action"] = "k8s.scale_deployment"
        row.proposal_snapshot_json = snap
        await db.commit()
        break
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": tamp_id})
    ).status_code == 409

    # 7. Changed live proposal -> 409
    prop_chg, chg_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=True
    )
    async for db in db_override():
        p = (
            await db.execute(
                select(RemediationProposal).where(RemediationProposal.id == uuid.UUID(prop_chg))
            )
        ).scalar_one()
        p.parameters_json = {"namespace": "app-prod", "deployment": "hacked"}
        await db.commit()
        break
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": chg_id})
    ).status_code == 409

    # 8 & 9. Missing decision -> 409; invalid SoD decision (decided_by == requested_by) -> 403
    _, nodec_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=True
    )
    async for db in db_override():
        dec = (
            await db.execute(
                select(ApprovalDecision).where(
                    ApprovalDecision.approval_request_id == uuid.UUID(nodec_id)
                )
            )
        ).scalar_one()
        dec.decided_by = uuid.UUID(operator["user"]["id"])
        await db.commit()
        break
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": nodec_id})
    ).status_code == 403
    async for db in db_override():
        dec = (
            await db.execute(
                select(ApprovalDecision).where(
                    ApprovalDecision.approval_request_id == uuid.UUID(nodec_id)
                )
            )
        ).scalar_one()
        await db.delete(dec)
        await db.commit()
        break
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": nodec_id})
    ).status_code == 409

    # 10, 11, 12. Unauthorized actor (Viewer), cross-workspace, cross-project
    _, good_id = await _create_and_approve(
        client,
        ws_id=ws_id,
        proj_id=proj_id,
        requester_h=op_h,
        approver_h=owner_h,
        incident_id=inc["id"],
        approve=True,
    )
    assert (
        await client.post(base_url, headers=viewer_h, json={"approval_request_id": good_id})
    ).status_code == 403
    assert (
        await client.post(base_url, headers=stranger_h, json={"approval_request_id": good_id})
    ).status_code in (403, 404)
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj2['id']}/executions",
            headers=owner_h,
            json={"approval_request_id": good_id},
        )
    ).status_code == 404

    # 13, 14, 15, 16. Action policy rejections: unknown action, shell chars, params, target
    _, nonexec_id = await _create_and_approve(
        client,
        ws_id=ws_id,
        proj_id=proj_id,
        requester_h=op_h,
        approver_h=owner_h,
        action="manual.config_review",
        approve=True,
    )
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": nonexec_id})
    ).status_code == 422

    _, shell_id = await _create_and_approve(
        client,
        ws_id=ws_id,
        proj_id=proj_id,
        requester_h=op_h,
        approver_h=owner_h,
        action="k8s.rollout_restart",
        parameters={"namespace": "app-prod", "deployment": "api; rm -rf /"},
        affected_resource={"kind": "Deployment", "name": "api; rm -rf /", "namespace": "app-prod"},
        approve=True,
    )
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": shell_id})
    ).status_code == 422

    _, unk_param_id = await _create_and_approve(
        client,
        ws_id=ws_id,
        proj_id=proj_id,
        requester_h=op_h,
        approver_h=owner_h,
        action="k8s.rollout_restart",
        parameters={"namespace": "app-prod", "deployment": "api", "cmd": "whoami"},
        approve=True,
    )
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": unk_param_id})
    ).status_code == 422

    _, mismatch_id = await _create_and_approve(
        client,
        ws_id=ws_id,
        proj_id=proj_id,
        requester_h=op_h,
        approver_h=owner_h,
        action="k8s.rollout_restart",
        parameters={"namespace": "app-prod", "deployment": "other-svc"},
        affected_resource={"kind": "Deployment", "name": "api", "namespace": "app-prod"},
        approve=True,
    )
    assert (
        await client.post(base_url, headers=owner_h, json={"approval_request_id": mismatch_id})
    ).status_code == 422

    # 23 & 17. Successful mocked execution with verification + idempotency + duplicate block
    exec_res = await client.post(
        base_url,
        headers=op_h,
        json={"approval_request_id": good_id, "idempotency_key": "idem-good-1"},
    )
    assert exec_res.status_code == 201
    job = exec_res.json()
    assert job["status"] == "succeeded"
    assert job["verification_status"] == "verified"
    assert job["adapter_mode"] == "mock"

    # Same idempotency key returns same job without duplicating
    idem_replay = await client.post(
        base_url,
        headers=op_h,
        json={"approval_request_id": good_id, "idempotency_key": "idem-good-1"},
    )
    assert idem_replay.status_code == 201
    assert idem_replay.json()["id"] == job["id"]

    # Different idempotency key for same approval -> 409
    dup_exec = await client.post(
        base_url,
        headers=op_h,
        json={"approval_request_id": good_id, "idempotency_key": "idem-good-2"},
    )
    assert dup_exec.status_code == 409

    # Audit & incident timeline recorded
    audit_res = await client.get(f"{base_url}/{job['id']}/audit", headers=owner_h)
    assert [e["event_type"] for e in audit_res.json()] == [
        "execution_authorized",
        "execution_started",
        "execution_completed",
        "execution_verified",
    ]
    tl_res = await client.get(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{inc['id']}/timeline",
        headers=owner_h,
    )
    assert any(e["event_type"] == "execution_succeeded" for e in tl_res.json())

    # 18. Concurrent execution requests cannot duplicate an action
    _, conc_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=True
    )
    c_a, c_b = await asyncio.gather(
        client.post(
            base_url,
            headers=op_h,
            json={"approval_request_id": conc_id, "idempotency_key": "conc-key-a"},
        ),
        client.post(
            base_url,
            headers=owner_h,
            json={"approval_request_id": conc_id, "idempotency_key": "conc-key-b"},
        ),
    )
    assert sorted([c_a.status_code, c_b.status_code]) == [201, 409]
    async for db in db_override():
        cnt = (
            await db.execute(
                select(func.count(ExecutionJob.id)).where(
                    ExecutionJob.approval_request_id == uuid.UUID(conc_id)
                )
            )
        ).scalar_one()
        assert cnt == 1
        break

    # 19, 21, 22, 24. Adapter failure + secret redaction, verification failure, timeout
    class _FailAdapter:
        mode = "mock"

        async def execute(self, action_name: str, parameters: dict) -> AdapterExecutionResult:
            return AdapterExecutionResult(
                accepted=True,
                started=True,
                completed=False,
                output_summary="",
                error="Failed auth with password=SuperSecret123 Bearer tok_abc",
            )

        async def verify(self, action_name: str, parameters: dict) -> AdapterVerificationResult:
            return AdapterVerificationResult(verified=True, summary="ok", details={})

    app.dependency_overrides[get_execution_adapter] = lambda: _FailAdapter()
    _, fail_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=True
    )
    fail_job = (
        await client.post(base_url, headers=op_h, json={"approval_request_id": fail_id})
    ).json()
    assert fail_job["status"] == "failed"
    assert fail_job["verification_status"] == "skipped"
    assert "SuperSecret123" not in (fail_job["error_message"] or "")
    assert "tok_abc" not in (fail_job["error_message"] or "")
    assert "[REDACTED]" in (fail_job["error_message"] or "")

    class _VerifyFailAdapter:
        mode = "mock"

        async def execute(self, action_name: str, parameters: dict) -> AdapterExecutionResult:
            return AdapterExecutionResult(
                accepted=True, started=True, completed=True, output_summary="Restart sent"
            )

        async def verify(self, action_name: str, parameters: dict) -> AdapterVerificationResult:
            return AdapterVerificationResult(
                verified=False,
                summary="Deployment readyReplicas=0 != 2",
                details={"ready": 0},
            )

    app.dependency_overrides[get_execution_adapter] = lambda: _VerifyFailAdapter()
    _, vfail_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=True
    )
    vfail_job = (
        await client.post(base_url, headers=op_h, json={"approval_request_id": vfail_id})
    ).json()
    assert vfail_job["status"] == "verification_failed"
    assert vfail_job["verification_status"] == "failed"

    class _TimeoutAdapter:
        mode = "mock"

        async def execute(self, action_name: str, parameters: dict) -> AdapterExecutionResult:
            raise TimeoutError("Timed out")

        async def verify(self, action_name: str, parameters: dict) -> AdapterVerificationResult:
            return AdapterVerificationResult(verified=True, summary="ok", details={})

    app.dependency_overrides[get_execution_adapter] = lambda: _TimeoutAdapter()
    _, to_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=True
    )
    to_job = (
        await client.post(base_url, headers=op_h, json={"approval_request_id": to_id})
    ).json()
    assert to_job["status"] == "timed_out"
    app.dependency_overrides.pop(get_execution_adapter, None)

    # 20. Cancellation handling (pending job -> cancelled; terminal job -> 409)
    assert (
        await client.post(
            f"{base_url}/{job['id']}/cancel", headers=op_h, json={"reason": "Too late"}
        )
    ).status_code == 409

    # Insert a pending ExecutionJob and cancel it
    _, pend_exec_app_id = await _create_and_approve(
        client, ws_id=ws_id, proj_id=proj_id, requester_h=op_h, approver_h=owner_h, approve=True
    )
    pend_job_id = uuid.uuid4()
    async for db in db_override():
        app_row = (
            await db.execute(
                select(ApprovalRequest).where(ApprovalRequest.id == uuid.UUID(pend_exec_app_id))
            )
        ).scalar_one()
        dec_row = (
            await db.execute(
                select(ApprovalDecision).where(
                    ApprovalDecision.approval_request_id == app_row.id
                )
            )
        ).scalar_one()
        db.add(
            ExecutionJob(
                id=pend_job_id,
                workspace_id=uuid.UUID(ws_id),
                project_id=uuid.UUID(proj_id),
                approval_request_id=app_row.id,
                decision_id=dec_row.id,
                proposal_id=app_row.proposal_id,
                initiated_by=uuid.UUID(operator["user"]["id"]),
                idempotency_key=f"pend-{pend_job_id}",
                action_name="k8s.rollout_restart",
                resource_type="Deployment",
                validated_parameters_json={"namespace": "app-prod", "deployment": "api"},
                snapshot_sha256=app_row.snapshot_sha256,
                adapter_mode="mock",
                status="pending",
                verification_status="pending",
                verification_details_json={},
            )
        )
        await db.commit()
        break
    canc_exec = await client.post(
        f"{base_url}/{pend_job_id}/cancel",
        headers=op_h,
        json={"reason": "Aborted before start"},
    )
    assert canc_exec.status_code == 200
    assert canc_exec.json()["status"] == "cancelled"

    # 25. Overview & audit consistency
    ov = (await client.get(f"{base_url}/overview", headers=owner_h)).json()
    assert ov["succeeded"] >= 1
    assert ov["failed"] >= 1
    assert ov["verification_failed"] >= 1
    assert ov["timed_out"] >= 1
    assert ov["cancelled"] >= 1
    async for db in db_override():
        audit_cnt = (
            await db.execute(
                select(func.count(ExecutionAuditEvent.id)).where(
                    ExecutionAuditEvent.execution_job_id == uuid.UUID(fail_job["id"])
                )
            )
        ).scalar_one()
        assert audit_cnt >= 2
        break
