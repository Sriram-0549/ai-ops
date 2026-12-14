import uuid

from httpx import AsyncClient
from sqlalchemy import select

from app.db.session import get_db_session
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


async def _prepare_approved_request(client: AsyncClient, prefix: str):
    owner = await _reg(client, f"{prefix}-owner@nexus.dev", "Owner")
    operator = await _reg(client, f"{prefix}-op@nexus.dev", "Operator")
    owner_h = _auth(owner["access_token"])
    op_h = _auth(operator["access_token"])

    ws = (
        await client.post("/api/v1/workspaces", headers=owner_h, json={"name": f"{prefix} WS"})
    ).json()
    ws_id = ws["id"]
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Prod", "primary_namespace": "app-prod"},
        )
    ).json()
    proj_id = proj["id"]

    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": f"{prefix}-op@nexus.dev", "role_slug": "operator"},
    )

    prop = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/proposals",
            headers=op_h,
            json={
                "problem_summary": "API pod unhealthy",
                "affected_resource": {"kind": "Deployment", "name": "api", "namespace": "app-prod"},
                "proposed_action": "k8s.rollout_restart",
                "parameters": {"namespace": "app-prod", "deployment": "api"},
                "rationale": "Restart clears stale lock",
                "expected_result": "Deployment ready",
                "potential_risks": "Brief restart",
            },
        )
    ).json()

    app_req = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
            headers=op_h,
            json={"proposal_id": prop["id"], "request_reason": "Execute restart"},
        )
    ).json()

    dec = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_req['id']}/approve",
        headers=owner_h,
        json={"comment": "Approved"},
    )
    assert dec.status_code == 200
    return ws_id, proj_id, app_req["id"], op_h


async def test_execution_commits_running_state_before_adapter_io(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    app, _ = test_app
    ws_id, proj_id, app_id, op_h = await _prepare_approved_request(client, "p14-precommit")
    db_override = app.dependency_overrides[get_db_session]
    observed_mid_execution: dict[str, object] = {}

    class _ObservingAdapter:
        mode = "mock"

        async def execute(self, action_name: str, parameters: dict) -> AdapterExecutionResult:
            # Open a separate DB session during adapter.execute() to prove the
            # running ExecutionJob and initial audit events are already committed.
            async for separate_db in db_override():
                job = (
                    await separate_db.execute(
                        select(ExecutionJob).where(
                            ExecutionJob.approval_request_id == uuid.UUID(app_id)
                        )
                    )
                ).scalar_one_or_none()
                if job is not None:
                    observed_mid_execution["status"] = job.status
                    events = (
                        await separate_db.execute(
                            select(ExecutionAuditEvent).where(
                                ExecutionAuditEvent.execution_job_id == job.id
                            )
                        )
                    ).scalars().all()
                    observed_mid_execution["events"] = [e.event_type for e in events]
                break
            return AdapterExecutionResult(
                accepted=True,
                started=True,
                completed=True,
                output_summary="Mock executed cleanly",
            )

        async def verify(self, action_name: str, parameters: dict) -> AdapterVerificationResult:
            return AdapterVerificationResult(
                verified=True, summary="Verified", details={"ok": True}
            )

    app.dependency_overrides[get_execution_adapter] = lambda: _ObservingAdapter()
    try:
        res = await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/executions",
            headers=op_h,
            json={"approval_request_id": app_id, "idempotency_key": "p14-precommit-1"},
        )
    finally:
        app.dependency_overrides.pop(get_execution_adapter, None)

    assert res.status_code == 201
    assert observed_mid_execution.get("status") == "running"
    assert "execution_authorized" in observed_mid_execution.get("events", [])
    assert "execution_started" in observed_mid_execution.get("events", [])
    assert res.json()["status"] == "succeeded"
    assert res.json()["verification_status"] == "verified"


async def test_execution_persists_exception_and_timeout_in_new_transaction(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    app, _ = test_app
    ws_id, proj_id, app_id_err, op_h = await _prepare_approved_request(client, "p14-err")

    class _BoomAdapter:
        mode = "mock"

        async def execute(self, action_name: str, parameters: dict) -> AdapterExecutionResult:
            raise RuntimeError("Adapter crashed with token=secret_abc_123")

        async def verify(self, action_name: str, parameters: dict) -> AdapterVerificationResult:
            return AdapterVerificationResult(verified=True, summary="ok", details={})

    app.dependency_overrides[get_execution_adapter] = lambda: _BoomAdapter()
    try:
        err_res = await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/executions",
            headers=op_h,
            json={"approval_request_id": app_id_err, "idempotency_key": "p14-err-1"},
        )
    finally:
        app.dependency_overrides.pop(get_execution_adapter, None)

    assert err_res.status_code == 201
    body = err_res.json()
    assert body["status"] == "failed"
    assert body["verification_status"] == "skipped"
    assert "secret_abc_123" not in (body["error_message"] or "")
    assert "[REDACTED]" in (body["error_message"] or "")

    # Timeout + idempotency replay check
    ws2, proj2, app_id_to, op2_h = await _prepare_approved_request(client, "p14-to")
    calls = {"count": 0}

    class _TimeoutAdapter:
        mode = "mock"

        async def execute(self, action_name: str, parameters: dict) -> AdapterExecutionResult:
            calls["count"] += 1
            raise TimeoutError("Timed out")

        async def verify(self, action_name: str, parameters: dict) -> AdapterVerificationResult:
            return AdapterVerificationResult(verified=True, summary="ok", details={})

    app.dependency_overrides[get_execution_adapter] = lambda: _TimeoutAdapter()
    try:
        to_res = await client.post(
            f"/api/v1/workspaces/{ws2}/projects/{proj2}/executions",
            headers=op2_h,
            json={"approval_request_id": app_id_to, "idempotency_key": "p14-to-1"},
        )
        replay = await client.post(
            f"/api/v1/workspaces/{ws2}/projects/{proj2}/executions",
            headers=op2_h,
            json={"approval_request_id": app_id_to, "idempotency_key": "p14-to-1"},
        )
    finally:
        app.dependency_overrides.pop(get_execution_adapter, None)

    assert to_res.status_code == 201
    assert to_res.json()["status"] == "timed_out"
    assert replay.status_code == 201
    assert replay.json()["id"] == to_res.json()["id"]
    assert calls["count"] == 1
