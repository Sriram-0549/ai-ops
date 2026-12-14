from datetime import datetime, timezone

from httpx import AsyncClient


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


async def test_incident_auto_creation_resolution_lifecycle_and_evidence(
    client: AsyncClient,
) -> None:
    owner = await _register_user(client, "inc-owner@nexus.dev", "Inc Owner")
    viewer = await _register_user(client, "inc-viewer@nexus.dev", "Inc Viewer")
    stranger = await _register_user(client, "inc-stranger@nexus.dev", "Stranger")

    owner_h = _auth(owner["access_token"])
    viewer_h = _auth(viewer["access_token"])
    stranger_h = _auth(stranger["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "Inc WS"})).json()
    ws_id = ws["id"]
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Inc Cluster", "primary_namespace": "app-prod"},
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
        json={"email": "inc-viewer@nexus.dev", "role_slug": "viewer"},
    )

    # Register & enroll connector
    conn = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors",
            headers=owner_h,
            json={"name": "inc-agent", "connector_type": "kubernetes"},
        )
    ).json()
    enroll = (
        await client.post(
            "/api/v1/connectors/enroll",
            json={"bootstrap_token": conn["bootstrap_token"], "agent_version": "0.1.0"},
        )
    ).json()
    conn_h = {
        "Authorization": f"Bearer {enroll['access_token']}",
        "X-Connector-Id": conn["connector"]["id"],
    }

    # Create alert rule for pod_not_ready
    await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/alerts/rules",
        headers=owner_h,
        json={"name": "Pod Not Ready", "condition_type": "pod_not_ready", "severity": "critical"},
    )

    # 1. Ingest unhealthy pod -> auto-creates 1 incident
    now = datetime.now(timezone.utc).isoformat()
    inv_payload = {
        "source": "kubernetes",
        "connector_id": conn["connector"]["id"],
        "project_id": proj_id,
        "collected_at": now,
        "discovery_status": "collected",
        "pods": [
            {
                "name": "api-0",
                "namespace": "app-prod",
                "phase": "Running",
                "ready": False,
                "restart_count": 2,
            }
        ],
    }
    res_inv1 = await client.post("/api/v1/connectors/inventory", headers=conn_h, json=inv_payload)
    assert res_inv1.status_code == 200
    # Re-ingest same unhealthy pod -> no duplicate incident
    res_inv2 = await client.post("/api/v1/connectors/inventory", headers=conn_h, json=inv_payload)
    assert res_inv2.status_code == 200

    inc_list = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents",
            headers=viewer_h,
        )
    ).json()
    assert inc_list["total"] == 1
    auto_inc = inc_list["items"][0]
    assert auto_inc["incident_key"] == "INC-0001"
    assert auto_inc["source"] == "alert"
    assert auto_inc["severity"] == "critical"
    assert auto_inc["status"] == "open"

    # Evidence bundle already contains linked alert and resource
    ev_bundle = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{auto_inc['id']}/evidence",
            headers=viewer_h,
        )
    ).json()
    assert len(ev_bundle["alerts"]) == 1
    assert len(ev_bundle["resources"]) == 1

    # 2. Pod recovers -> alert clears & auto-incident resolves
    healthy_payload = {
        **inv_payload,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "pods": [
            {
                "name": "api-0",
                "namespace": "app-prod",
                "phase": "Running",
                "ready": True,
                "restart_count": 2,
            }
        ],
    }
    res_healthy = await client.post(
        "/api/v1/connectors/inventory", headers=conn_h, json=healthy_payload
    )
    assert res_healthy.status_code == 200
    auto_after = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{auto_inc['id']}",
            headers=viewer_h,
        )
    ).json()
    assert auto_after["status"] == "resolved"

    # 3. Manual incident lifecycle, RBAC, assignment validation, AI linking, & isolation
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents",
            headers=viewer_h,
            json={"title": "Viewer cannot create"},
        )
    ).status_code == 403

    manual = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents",
            headers=owner_h,
            json={
                "title": "Manual latency spike",
                "description": "P99 latency > 2s",
                "severity": "high",
            },
        )
    ).json()
    assert manual["incident_key"] == "INC-0002"
    m_id = manual["id"]

    # Acknowledge & assign
    ack = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{m_id}/acknowledge",
        headers=owner_h,
    )
    assert ack.status_code == 200
    assert ack.json()["status"] == "acknowledged"

    # Stranger (not in workspace) cannot be assigned
    bad_assign = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{m_id}/assign",
        headers=owner_h,
        json={"assigned_to": stranger["user"]["id"]},
    )
    assert bad_assign.status_code == 400
    assert bad_assign.json()["error"]["code"] == "ASSIGNEE_NOT_IN_WORKSPACE"

    good_assign = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{m_id}/assign",
        headers=owner_h,
        json={"assigned_to": viewer["user"]["id"]},
    )
    assert good_assign.status_code == 200
    assert good_assign.json()["assigned_to"] == viewer["user"]["id"]

    # Trigger AI investigation from incident (continues normally even with AI provider unconfigured)
    ai_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{m_id}/investigations",
        headers=owner_h,
    )
    assert ai_res.status_code == 201
    assert ai_res.json()["investigation"]["status"] == "unavailable"

    # Cross-project evidence rejection (resource from proj1 cannot be linked to incident in proj2)
    other_inc = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj2['id']}/incidents",
            headers=owner_h,
            json={"title": "Other project incident"},
        )
    ).json()
    cross_ev = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj2['id']}/incidents/{other_inc['id']}/evidence",
        headers=owner_h,
        json={
            "evidence_type": "resource",
            "reference_id": ev_bundle["resources"][0]["id"],
        },
    )
    assert cross_ev.status_code == 404

    # Resolve -> Reopen -> Resolve -> Close -> Cannot reopen closed
    res_inc = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{m_id}/resolve",
        headers=owner_h,
        json={"resolution_summary": "Rolled back bad config"},
    )
    assert res_inc.status_code == 200
    assert res_inc.json()["status"] == "resolved"

    reopen = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{m_id}/reopen",
        headers=owner_h,
    )
    assert reopen.status_code == 200
    assert reopen.json()["status"] == "open"

    await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{m_id}/resolve",
        headers=owner_h,
        json={"resolution_summary": "Verified stable"},
    )
    closed = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{m_id}/close",
        headers=owner_h,
    )
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"

    invalid_reopen = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{m_id}/reopen",
        headers=owner_h,
    )
    assert invalid_reopen.status_code == 409

    # Timeline recorded all events
    timeline = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents/{m_id}/timeline",
            headers=viewer_h,
        )
    ).json()
    assert len(timeline) >= 6

    # Cross-workspace isolation
    assert (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents",
            headers=stranger_h,
        )
    ).status_code == 403
