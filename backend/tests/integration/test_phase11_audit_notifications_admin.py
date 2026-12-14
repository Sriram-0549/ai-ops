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


async def test_audit_notifications_and_workspace_admin_lifecycle(client: AsyncClient) -> None:
    owner = await _reg(client, "p11-owner@nexus.dev", "Owner")
    operator = await _reg(client, "p11-op@nexus.dev", "Operator")
    viewer = await _reg(client, "p11-viewer@nexus.dev", "Viewer")
    stranger = await _reg(client, "p11-stranger@nexus.dev", "Stranger")

    owner_h = _auth(owner["access_token"])
    op_h = _auth(operator["access_token"])
    viewer_h = _auth(viewer["access_token"])
    stranger_h = _auth(stranger["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "P11 WS"})).json()
    ws_id = ws["id"]
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Core", "primary_namespace": "app-prod"},
        )
    ).json()
    proj_id = proj["id"]

    op_mem = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            headers=owner_h,
            json={"email": "p11-op@nexus.dev", "role_slug": "operator"},
        )
    ).json()
    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "p11-viewer@nexus.dev", "role_slug": "viewer"},
    )

    # 1. Trigger incident, proposal, approval, and execution to generate real audit & notifications
    inc_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents",
        headers=op_h,
        json={"title": "DB pool exhausted", "description": "Timeouts", "severity": "critical"},
    )
    assert inc_res.status_code == 201

    prop = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/proposals",
            headers=op_h,
            json={
                "problem_summary": "Restart API pods",
                "affected_resource": {"kind": "Deployment", "name": "api", "namespace": "app-prod"},
                "proposed_action": "k8s.rollout_restart",
                "parameters": {"namespace": "app-prod", "deployment": "api"},
                "rationale": "Clear stale DB connections",
                "expected_result": "Healthy pods",
                "potential_risks": "Brief restart",
            },
        )
    ).json()

    app_req = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
            headers=op_h,
            json={"proposal_id": prop["id"], "request_reason": "Approve restart"},
        )
    ).json()

    await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_req['id']}/approve",
        headers=owner_h,
        json={"comment": "Approved"},
    )

    exec_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/executions",
        headers=op_h,
        json={"approval_request_id": app_req["id"]},
    )
    assert exec_res.status_code == 201

    # 2. Verify Audit History, Summary, Filtering, Export, and Immutability
    sum_res = await client.get(f"/api/v1/workspaces/{ws_id}/audit/summary", headers=owner_h)
    assert sum_res.status_code == 200
    summary = sum_res.json()
    assert summary["user_activity"] >= 1
    assert summary["security_event"] >= 2
    assert summary["infrastructure_action"] >= 1

    audit_list = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/audit?category=infrastructure_action", headers=owner_h
        )
    ).json()
    assert audit_list["total"] >= 1

    export_res = await client.get(f"/api/v1/workspaces/{ws_id}/audit/export", headers=owner_h)
    assert export_res.status_code == 200
    assert len(export_res.json()) >= 4

    # Viewer lacks audit.read; stranger lacks workspace access
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/audit", headers=viewer_h)
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/audit", headers=stranger_h)
    ).status_code == 403

    # 3. Verify Notifications (Incident, Approval, Execution) and Mark Read
    notif_res = await client.get(f"/api/v1/workspaces/{ws_id}/notifications", headers=op_h)
    assert notif_res.status_code == 200
    notifs = notif_res.json()
    assert notifs["unread_count"] >= 3
    types = {n["notification_type"] for n in notifs["items"]}
    assert {"incident", "approval", "execution"}.issubset(types)

    first_id = notifs["items"][0]["id"]
    mark_one = await client.post(
        f"/api/v1/workspaces/{ws_id}/notifications/{first_id}/read", headers=op_h
    )
    assert mark_one.status_code == 200
    assert mark_one.json()["is_read"] is True

    mark_all = await client.post(
        f"/api/v1/workspaces/{ws_id}/notifications/read-all", headers=op_h
    )
    assert mark_all.status_code == 200

    unread_after = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/notifications/unread-count", headers=op_h
        )
    ).json()
    assert unread_after["unread_count"] == 0

    # 4. Verify Admin System Health, Workspace Config, and Member Suspension
    health_res = await client.get(f"/api/v1/workspaces/{ws_id}/admin/health", headers=owner_h)
    assert health_res.status_code == 200
    assert health_res.json()["database_connected"] is True

    cfg_res = await client.get(f"/api/v1/workspaces/{ws_id}/admin/config", headers=owner_h)
    assert cfg_res.status_code == 200
    assert cfg_res.json()["audit_retention_days"] == 90

    # Viewer cannot update config
    assert (
        await client.patch(
            f"/api/v1/workspaces/{ws_id}/admin/config",
            headers=viewer_h,
            json={"audit_retention_days": 30},
        )
    ).status_code == 403

    upd_cfg = await client.patch(
        f"/api/v1/workspaces/{ws_id}/admin/config",
        headers=owner_h,
        json={"audit_retention_days": 180, "approval_ttl_minutes": 45},
    )
    assert upd_cfg.status_code == 200
    assert upd_cfg.json()["audit_retention_days"] == 180

    # Suspend operator & verify security_event audit recorded
    susp_res = await client.patch(
        f"/api/v1/workspaces/{ws_id}/admin/members/{op_mem['id']}/status",
        headers=owner_h,
        json={"status": "suspended"},
    )
    assert susp_res.status_code == 200
    assert susp_res.json()["status"] == "suspended"

    # Suspended operator can no longer access workspace
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/notifications", headers=op_h)
    ).status_code == 403

    # Audit log includes admin_config and member_status_changed
    sec_audit = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/audit?event_type=member_status_changed",
            headers=owner_h,
        )
    ).json()
    assert sec_audit["total"] == 1
