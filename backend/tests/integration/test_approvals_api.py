import uuid
from datetime import timedelta

from httpx import AsyncClient
from sqlalchemy import select

from app.db.base import utcnow
from app.db.session import get_db_session
from app.modules.ai_agent.models import RemediationProposal
from app.modules.approvals.models import ApprovalRequest


async def _register_user(client: AsyncClient, email: str, full_name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "full_name": full_name,
            "password": "StrongPassword123",
        },
    )
    assert res.status_code == 201
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _create_proposal(
    client: AsyncClient,
    headers: dict[str, str],
    ws_id: str,
    proj_id: str,
    action: str = "k8s.rollout_restart",
) -> dict:
    res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/proposals",
        headers=headers,
        json={
            "problem_summary": "API pods in CrashLoopBackOff",
            "affected_resource": {"kind": "Deployment", "name": "api", "namespace": "app-prod"},
            "proposed_action": action,
            "parameters": {"namespace": "app-prod", "deployment": "api"},
            "rationale": "Restarting clears stale config lock",
            "expected_result": "Deployment reaches 2/2 ready",
            "potential_risks": "Brief pod recycling",
            "required_permission": "approvals.decide",
        },
    )
    assert res.status_code == 201
    return res.json()


async def test_approval_lifecycle_sod_snapshot_and_isolation(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    app, _settings = test_app
    owner = await _register_user(client, "app-owner@nexus.dev", "Owner User")
    operator = await _register_user(client, "app-operator@nexus.dev", "Operator User")
    viewer = await _register_user(client, "app-viewer@nexus.dev", "Viewer User")
    stranger = await _register_user(client, "app-stranger@nexus.dev", "Stranger User")

    owner_h = _auth(owner["access_token"])
    op_h = _auth(operator["access_token"])
    viewer_h = _auth(viewer["access_token"])
    stranger_h = _auth(stranger["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "App WS"})).json()
    ws_id = ws["id"]
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Prod Cluster", "primary_namespace": "app-prod"},
        )
    ).json()
    proj_id = proj["id"]
    proj2 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Other Cluster", "primary_namespace": "other"},
        )
    ).json()

    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "app-operator@nexus.dev", "role_slug": "operator"},
    )
    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "app-viewer@nexus.dev", "role_slug": "viewer"},
    )

    incident = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents",
            headers=op_h,
            json={
                "title": "API pods crashing",
                "description": "Repeated OOM kills",
                "severity": "high",
            },
        )
    ).json()
    inc_id = incident["id"]

    proposal = await _create_proposal(client, op_h, ws_id, proj_id)
    prop_id = proposal["id"]

    # Viewer cannot request approval
    v_req = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
        headers=viewer_h,
        json={"proposal_id": prop_id, "incident_id": inc_id, "request_reason": "Need fix"},
    )
    assert v_req.status_code == 403

    # Operator creates formal approval request
    create_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
        headers=op_h,
        json={
            "proposal_id": prop_id,
            "incident_id": inc_id,
            "request_reason": "Please approve restart",
            "expires_in_minutes": 30,
        },
    )
    assert create_res.status_code == 201
    approval = create_res.json()
    app_id = approval["id"]
    assert approval["status"] == "pending"
    assert approval["hash_verified"] is True
    assert len(approval["snapshot_sha256"]) == 64
    assert approval["proposal_snapshot_json"]["proposed_action"] == "k8s.rollout_restart"

    # Dashboard summary counts pending_approvals
    summary_res = await client.get(
        f"/api/v1/workspaces/{ws_id}/dashboard/summary", headers=owner_h
    )
    assert summary_res.status_code == 200
    assert summary_res.json()["pending_approvals"] == 1

    # Duplicate active approval request for same proposal is rejected
    dup_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
        headers=owner_h,
        json={"proposal_id": prop_id, "request_reason": "Duplicate"},
    )
    assert dup_res.status_code == 409

    # Snapshot endpoint verifies hash
    snap_res = await client.get(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/snapshot",
        headers=owner_h,
    )
    assert snap_res.status_code == 200
    assert snap_res.json()["hash_verified"] is True

    # Separation of duties: requester (operator) cannot approve own request
    # Even if operator has approvals.request, they also lack approvals.decide (403);
    # test owner self-approval block explicitly below as well.
    op_approve = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/approve",
        headers=op_h,
        json={"comment": "self"},
    )
    assert op_approve.status_code == 403

    # Viewer cannot approve
    v_approve = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/approve",
        headers=viewer_h,
        json={"comment": "nope"},
    )
    assert v_approve.status_code == 403

    # Cross-workspace & cross-project isolation
    stranger_get = await client.get(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}",
        headers=stranger_h,
    )
    assert stranger_get.status_code in (403, 404)

    other_proj_get = await client.get(
        f"/api/v1/workspaces/{ws_id}/projects/{proj2['id']}/approvals/{app_id}",
        headers=owner_h,
    )
    assert other_proj_get.status_code == 404

    # Owner (different user with approvals.decide) approves
    approve_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/approve",
        headers=owner_h,
        json={"comment": "Verified incident impact and snapshot"},
    )
    assert approve_res.status_code == 200
    approved = approve_res.json()
    assert approved["status"] == "approved"
    assert len(approved["decisions"]) == 1
    assert approved["decisions"][0]["decision"] == "approve"
    assert approved["decisions"][0]["audit_metadata_json"]["execution_triggered"] is False

    # Duplicate decision on already-decided request is rejected
    dup_decide = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/reject",
        headers=owner_h,
        json={"comment": "Too late"},
    )
    assert dup_decide.status_code == 409

    # History & Incident timeline updated
    hist_res = await client.get(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_id}/history",
        headers=owner_h,
    )
    assert hist_res.status_code == 200
    event_types = [e["event_type"] for e in hist_res.json()]
    assert "approval_requested" in event_types
    assert "approval_approved" in event_types

    tl_res = await client.get(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{inc_id}/timeline",
        headers=owner_h,
    )
    assert any(e["event_type"] == "approval_approved" for e in tl_res.json())

    # Overview counts reflect 1 approved, 0 pending
    ov = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/overview",
            headers=owner_h,
        )
    ).json()
    assert ov["approved"] == 1
    assert ov["pending"] == 0

    # Ensure owner cannot self-approve their own request (SoD check even with owner role)
    prop_owner = await _create_proposal(
        client, owner_h, ws_id, proj_id, action="k8s.scale_deployment"
    )
    own_req = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
            headers=owner_h,
            json={"proposal_id": prop_owner["id"], "request_reason": "Owner request"},
        )
    ).json()
    self_approve = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{own_req['id']}/approve",
        headers=owner_h,
        json={"comment": "Self approval should fail"},
    )
    assert self_approve.status_code == 403
    assert "Separation of duties" in self_approve.json()["detail"]

    # Cancel own pending request
    cancel_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{own_req['id']}/cancel",
        headers=owner_h,
        json={"reason": "No longer needed"},
    )
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "cancelled"

    # Snapshot tampering detection & expiration handling
    prop_tamper = await _create_proposal(
        client, op_h, ws_id, proj_id, action="k8s.rollback_deployment"
    )
    tamper_req = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
            headers=op_h,
            json={"proposal_id": prop_tamper["id"], "request_reason": "Tamper test"},
        )
    ).json()

    # Mutate underlying proposal in DB to simulate drift
    db_override = app.dependency_overrides[get_db_session]
    async for db_session in db_override():
        db_prop = (
            await db_session.execute(
                select(RemediationProposal).where(
                    RemediationProposal.id == uuid.UUID(prop_tamper["id"])
                )
            )
        ).scalar_one()
        db_prop.proposed_action = "delete_namespace"
        await db_session.commit()
        break

    tamper_approve = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{tamper_req['id']}/approve",
        headers=owner_h,
        json={"comment": "Should fail hash check"},
    )
    assert tamper_approve.status_code == 409
    assert "changed after submission" in tamper_approve.json()["detail"]

    # Expiration handling
    prop_exp = await _create_proposal(
        client, op_h, ws_id, proj_id, action="manual.config_review"
    )
    exp_req = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
            headers=op_h,
            json={"proposal_id": prop_exp["id"], "request_reason": "Expiry test"},
        )
    ).json()
    async for db_session in db_override():
        db_app = (
            await db_session.execute(
                select(ApprovalRequest).where(ApprovalRequest.id == uuid.UUID(exp_req["id"]))
            )
        ).scalar_one()
        db_app.expires_at = utcnow() - timedelta(minutes=5)
        await db_session.commit()
        break

    exp_approve = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{exp_req['id']}/approve",
        headers=owner_h,
        json={"comment": "Expired"},
    )
    assert exp_approve.status_code == 409
    assert "expired" in exp_approve.json()["detail"].lower()

    fetched_exp = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{exp_req['id']}",
            headers=owner_h,
        )
    ).json()
    assert fetched_exp["status"] == "expired"
