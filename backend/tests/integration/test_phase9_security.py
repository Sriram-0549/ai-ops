import asyncio
import uuid
from datetime import timedelta

from httpx import AsyncClient
from sqlalchemy import func, select

from app.db.base import utcnow
from app.db.session import get_db_session
from app.modules.ai_agent.models import RemediationProposal
from app.modules.approvals.models import (
    ApprovalDecision,
    ApprovalHistoryEvent,
    ApprovalRequest,
)
from app.modules.approvals.snapshot import verify_proposal_snapshot
from app.modules.workspaces.models import WorkspaceMember


async def _register(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123"},
    )
    assert res.status_code == 201
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _setup_workspace(client: AsyncClient):
    owner = await _register(client, "sec-owner@nexus.dev", "Owner")
    admin = await _register(client, "sec-admin@nexus.dev", "Admin")
    operator = await _register(client, "sec-op@nexus.dev", "Operator")
    viewer = await _register(client, "sec-viewer@nexus.dev", "Viewer")
    stranger = await _register(client, "sec-stranger@nexus.dev", "Stranger")

    owner_h = _auth(owner["access_token"])
    admin_h = _auth(admin["access_token"])
    op_h = _auth(operator["access_token"])
    viewer_h = _auth(viewer["access_token"])
    stranger_h = _auth(stranger["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "Sec WS"})).json()
    ws_id = ws["id"]
    ws_other = (
        await client.post("/api/v1/workspaces", headers=stranger_h, json={"name": "Other WS"})
    ).json()

    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Proj A", "primary_namespace": "app-prod"},
        )
    ).json()
    proj_b = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Proj B", "primary_namespace": "app-staging"},
        )
    ).json()

    for email, role in [
        ("sec-admin@nexus.dev", "admin"),
        ("sec-op@nexus.dev", "operator"),
        ("sec-viewer@nexus.dev", "viewer"),
    ]:
        await client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            headers=owner_h,
            json={"email": email, "role_slug": role},
        )

    return {
        "owner": owner,
        "admin": admin,
        "operator": operator,
        "viewer": viewer,
        "stranger": stranger,
        "owner_h": owner_h,
        "admin_h": admin_h,
        "op_h": op_h,
        "viewer_h": viewer_h,
        "stranger_h": stranger_h,
        "ws_id": ws_id,
        "ws_other_id": ws_other["id"],
        "proj_id": proj["id"],
        "proj_b_id": proj_b["id"],
    }


async def _make_proposal(
    client: AsyncClient, headers: dict[str, str], ws_id: str, proj_id: str, action: str
) -> dict:
    res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/proposals",
        headers=headers,
        json={
            "problem_summary": "Pods failing readiness",
            "affected_resource": {"kind": "Deployment", "name": "api", "namespace": "app-prod"},
            "proposed_action": action,
            "parameters": {"namespace": "app-prod", "deployment": "api"},
            "rationale": "Restart deployment",
            "expected_result": "Pods ready",
            "potential_risks": "Brief restart",
            "required_permission": "approvals.decide",
        },
    )
    assert res.status_code == 201
    return res.json()


async def test_phase9_security_remediation_suite(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    app, _ = test_app
    ctx = await _setup_workspace(client)
    ws_id, proj_id, proj_b_id = ctx["ws_id"], ctx["proj_id"], ctx["proj_b_id"]
    owner_h, admin_h, op_h = ctx["owner_h"], ctx["admin_h"], ctx["op_h"]
    viewer_h, stranger_h = ctx["viewer_h"], ctx["stranger_h"]
    db_override = app.dependency_overrides[get_db_session]

    # --- B1: Legacy Phase 7 endpoints retired (410) ---
    p_legacy = await _make_proposal(client, op_h, ws_id, proj_id, "k8s.rollout_restart")
    for path in ("approve", "reject"):
        r = await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/proposals/{p_legacy['id']}/{path}",
            headers=owner_h,
            json={"comment": "legacy bypass"},
        )
        assert r.status_code == 410
    listed = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/proposals",
            headers=owner_h,
        )
    ).json()["items"]
    assert all(
        item["approval_status"] == "pending"
        for item in listed
        if item["id"] == p_legacy["id"]
    )

    # --- B2: Concurrency safety for simultaneous approve/approve, approve/reject, reject/reject ---
    for action, endpoint_a, endpoint_b in [
        ("k8s.rollout_restart", "approve", "approve"),
        ("k8s.scale_deployment", "approve", "reject"),
        ("k8s.rollback_deployment", "reject", "reject"),
    ]:
        prop = await _make_proposal(client, op_h, ws_id, proj_id, action)
        req_res = await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
            headers=op_h,
            json={"proposal_id": prop["id"], "request_reason": "Concurrent test"},
        )
        assert req_res.status_code == 201
        app_id = req_res.json()["id"]

        res_a, res_b = await asyncio.gather(
            client.post(
                f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/{endpoint_a}",
                headers=owner_h,
                json={"comment": "owner concurrent"},
            ),
            client.post(
                f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/{endpoint_b}",
                headers=admin_h,
                json={"comment": "admin concurrent"},
            ),
        )
        statuses = sorted([res_a.status_code, res_b.status_code])
        assert statuses == [200, 409]

        async for db in db_override():
            dec_count = (
                await db.execute(
                    select(func.count(ApprovalDecision.id)).where(
                        ApprovalDecision.approval_request_id == uuid.UUID(app_id)
                    )
                )
            ).scalar_one()
            assert dec_count == 1
            break

    # --- B3: Direct stored-snapshot tampering, hash tampering, malformed, missing proposal ---
    p_snap = await _make_proposal(client, op_h, ws_id, proj_id, "manual.config_review")
    req_snap = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
            headers=op_h,
            json={"proposal_id": p_snap["id"], "request_reason": "Tamper checks"},
        )
    ).json()
    snap_id = req_snap["id"]

    # Mutate stored proposal_snapshot_json directly in DB
    async for db in db_override():
        row = (
            await db.execute(
                select(ApprovalRequest).where(ApprovalRequest.id == uuid.UUID(snap_id))
            )
        ).scalar_one()
        tampered = dict(row.proposal_snapshot_json)
        tampered["proposed_action"] = "rm -rf /"
        row.proposal_snapshot_json = tampered
        await db.commit()
        break

    snap_check = await client.get(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{snap_id}/snapshot",
        headers=owner_h,
    )
    assert snap_check.status_code == 200
    assert snap_check.json()["hash_verified"] is False

    tamper_approve = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{snap_id}/approve",
        headers=owner_h,
        json={"comment": "Should fail"},
    )
    assert tamper_approve.status_code == 409

    # Verify fail-closed when current_proposal is None or snapshot is malformed/hash altered
    async for db in db_override():
        row = (
            await db.execute(
                select(ApprovalRequest).where(ApprovalRequest.id == uuid.UUID(snap_id))
            )
        ).scalar_one()
        prop_obj = (
            await db.execute(
                select(RemediationProposal).where(
                    RemediationProposal.id == uuid.UUID(p_snap["id"])
                )
            )
        ).scalar_one()
        # Restore valid snapshot, test missing proposal -> must fail closed
        row.proposal_snapshot_json = req_snap["proposal_snapshot_json"]
        ok_missing, _ = verify_proposal_snapshot(row, None)
        assert ok_missing is False
        # Test malformed empty snapshot
        row.proposal_snapshot_json = {}
        ok_empty, _ = verify_proposal_snapshot(row, prop_obj)
        assert ok_empty is False
        # Test modified hash
        row.proposal_snapshot_json = req_snap["proposal_snapshot_json"]
        row.snapshot_sha256 = "0" * 64
        ok_hash, _ = verify_proposal_snapshot(row, prop_obj)
        assert ok_hash is False
        dec_count = (
            await db.execute(
                select(func.count(ApprovalDecision.id)).where(
                    ApprovalDecision.approval_request_id == uuid.UUID(snap_id)
                )
            )
        ).scalar_one()
        assert dec_count == 0
        break

    # --- B4: Unsupported mutation methods on approvals, snapshot, and history ---
    for path in (
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{snap_id}",
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{snap_id}/history",
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{snap_id}/snapshot",
    ):
        for method in ("put", "patch", "delete"):
            res = await getattr(client, method)(path, headers=owner_h)
            assert res.status_code in (404, 405)

    # --- B5 & B6: Tenant isolation + inactive/suspended member + viewer checks ---
    # Cross-project proposal/incident linking
    p_other_proj = await _make_proposal(client, owner_h, ws_id, proj_b_id, "k8s.rollout_restart")
    cross_proj_create = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
        headers=owner_h,
        json={"proposal_id": p_other_proj["id"], "request_reason": "Cross project"},
    )
    assert cross_proj_create.status_code == 404

    inc_b = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_b_id}/incidents",
            headers=owner_h,
            json={"title": "B incident", "description": "desc", "severity": "medium"},
        )
    ).json()
    p_valid = await _make_proposal(client, op_h, ws_id, proj_id, "docker.restart_container")
    cross_inc_create = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
        headers=op_h,
        json={
            "proposal_id": p_valid["id"],
            "incident_id": inc_b["id"],
            "request_reason": "Cross project incident",
        },
    )
    assert cross_inc_create.status_code == 404

    valid_req = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
            headers=op_h,
            json={"proposal_id": p_valid["id"], "request_reason": "Valid"},
        )
    ).json()
    v_id = valid_req["id"]

    # Cross-workspace checks
    for endpoint, method in [
        (f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{v_id}/approve", "post"),
        (f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{v_id}/reject", "post"),
        (f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{v_id}/cancel", "post"),
        (f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{v_id}/snapshot", "get"),
        (f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{v_id}/history", "get"),
    ]:
        if method == "post":
            r = await client.post(endpoint, headers=stranger_h, json={})
        else:
            r = await client.get(endpoint, headers=stranger_h)
        assert r.status_code in (403, 404)

    # Viewer cannot reject
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{v_id}/reject",
            headers=viewer_h,
            json={"comment": "viewer"},
        )
    ).status_code == 403

    # Suspended admin cannot decide
    async for db in db_override():
        admin_mem = (
            await db.execute(
                select(WorkspaceMember).where(
                    WorkspaceMember.workspace_id == uuid.UUID(ws_id),
                    WorkspaceMember.user_id == uuid.UUID(ctx["admin"]["user"]["id"]),
                )
            )
        ).scalar_one()
        admin_mem.status = "suspended"
        await db.commit()
        break

    suspended_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{v_id}/approve",
        headers=admin_h,
        json={"comment": "suspended"},
    )
    assert suspended_res.status_code == 403

    # --- B7: Expired requests cannot be approved or rejected ---
    async for db in db_override():
        row = (
            await db.execute(
                select(ApprovalRequest).where(ApprovalRequest.id == uuid.UUID(v_id))
            )
        ).scalar_one()
        row.expires_at = utcnow() - timedelta(minutes=1)
        await db.commit()
        break

    for ep in ("approve", "reject"):
        exp_res = await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{v_id}/{ep}",
            headers=owner_h,
            json={"comment": "expired"},
        )
        assert exp_res.status_code == 409

    # History records expiration
    hist = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{v_id}/history",
            headers=owner_h,
        )
    ).json()
    assert any(h["event_type"] == "approval_expired" for h in hist)
    assert not any(h["event_type"] in ("approval_approved", "approval_rejected") for h in hist)
    # Confirm ApprovalHistoryEvent count didn't include spurious approvals
    async for db in db_override():
        ev_cnt = (
            await db.execute(
                select(func.count(ApprovalHistoryEvent.id)).where(
                    ApprovalHistoryEvent.approval_request_id == uuid.UUID(v_id),
                    ApprovalHistoryEvent.event_type == "approval_expired",
                )
            )
        ).scalar_one()
        assert ev_cnt == 1
        break
