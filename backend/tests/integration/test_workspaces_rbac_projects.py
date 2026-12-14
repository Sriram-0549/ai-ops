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
    assert res.status_code == 201, res.text
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_workspace_lifecycle_invitations_and_projects(client: AsyncClient) -> None:
    owner = await _register_user(client, "owner@nexus.dev", "Workspace Owner")
    teammate = await _register_user(client, "teammate@nexus.dev", "Teammate Operator")
    stranger = await _register_user(client, "stranger@nexus.dev", "Stranger User")

    owner_headers = _auth(owner["access_token"])
    teammate_headers = _auth(teammate["access_token"])
    stranger_headers = _auth(stranger["access_token"])

    # Create workspace -> creator becomes owner
    ws_res = await client.post(
        "/api/v1/workspaces",
        headers=owner_headers,
        json={"name": "Platform Core", "description": "Primary production tenant"},
    )
    assert ws_res.status_code == 201, ws_res.text
    ws = ws_res.json()
    assert ws["slug"] == "platform-core"
    assert ws["role_slug"] == "owner"
    ws_id = ws["id"]

    # Create invitation for teammate as viewer
    inv_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/invitations",
        headers=owner_headers,
        json={"email": "teammate@nexus.dev", "role_slug": "viewer"},
    )
    assert inv_res.status_code == 201, inv_res.text
    invite_token = inv_res.json()["invite_token"]
    assert invite_token.startswith("nx_inv_")

    # Stranger cannot accept teammate's invitation
    bad_accept = await client.post(
        "/api/v1/workspaces/invitations/accept",
        headers=stranger_headers,
        json={"token": invite_token},
    )
    assert bad_accept.status_code == 403
    assert bad_accept.json()["error"]["code"] == "INVITATION_EMAIL_MISMATCH"

    # Teammate sees pending invitation and accepts it
    pending = await client.get("/api/v1/workspaces/invitations/pending", headers=teammate_headers)
    assert pending.status_code == 200
    assert len(pending.json()) == 1

    accepted = await client.post(
        "/api/v1/workspaces/invitations/accept",
        headers=teammate_headers,
        json={"token": invite_token},
    )
    assert accepted.status_code == 200
    assert accepted.json()["id"] == ws_id
    assert accepted.json()["role_slug"] == "viewer"

    # Owner creates a project with project-specific settings
    proj_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        headers=owner_headers,
        json={
            "name": "Payments Cluster",
            "environment": "prod",
            "runtime_type": "kubernetes",
            "primary_namespace": "payments-prod",
            "description": "Core payments workloads",
            "settings": {
                "log_retention_days": 30,
                "auto_triage_enabled": True,
                "max_replicas_limit": 15,
                "alert_cooldown_seconds": 600,
            },
        },
    )
    assert proj_res.status_code == 201, proj_res.text
    proj = proj_res.json()
    assert proj["slug"] == "payments-cluster"
    assert proj["settings"]["log_retention_days"] == 30
    assert proj["settings"]["auto_triage_enabled"] is True

    # Invalid RFC 1123 namespace is rejected
    bad_ns = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        headers=owner_headers,
        json={
            "name": "Bad NS",
            "primary_namespace": "INVALID_NS!",
        },
    )
    assert bad_ns.status_code == 422

    # Viewer can read project & dashboard summary, but cannot create/update/delete project
    viewer_list = await client.get(f"/api/v1/workspaces/{ws_id}/projects", headers=teammate_headers)
    assert viewer_list.status_code == 200
    assert len(viewer_list.json()) == 1

    viewer_summary = await client.get(
        f"/api/v1/workspaces/{ws_id}/dashboard/summary",
        headers=teammate_headers,
    )
    assert viewer_summary.status_code == 200
    assert viewer_summary.json()["active_projects"] == 1
    assert viewer_summary.json()["member_count"] == 2

    viewer_create = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects",
        headers=teammate_headers,
        json={"name": "Unauthorized"},
    )
    assert viewer_create.status_code == 403
    assert viewer_create.json()["error"]["code"] == "PERMISSION_DENIED"

    # Owner promotes teammate to admin via RBAC endpoint
    roles_res = await client.get(f"/api/v1/workspaces/{ws_id}/roles", headers=owner_headers)
    assert roles_res.status_code == 200
    roles_by_slug = {r["slug"]: r for r in roles_res.json()}
    assert {"owner", "admin", "operator", "developer", "viewer"} <= set(roles_by_slug.keys())

    members_res = await client.get(f"/api/v1/workspaces/{ws_id}/members", headers=owner_headers)
    teammate_member = next(m for m in members_res.json() if m["email"] == "teammate@nexus.dev")

    promote = await client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{teammate_member['id']}/role",
        headers=owner_headers,
        json={"role_id": roles_by_slug["admin"]["id"]},
    )
    assert promote.status_code == 200

    # Admin can update project settings, but cannot update workspace settings (owner-only)
    admin_patch_proj = await client.patch(
        f"/api/v1/workspaces/{ws_id}/projects/{proj['id']}",
        headers=teammate_headers,
        json={"description": "Updated by admin"},
    )
    assert admin_patch_proj.status_code == 200
    assert admin_patch_proj.json()["description"] == "Updated by admin"

    admin_patch_ws = await client.patch(
        f"/api/v1/workspaces/{ws_id}",
        headers=teammate_headers,
        json={"name": "Hijacked"},
    )
    assert admin_patch_ws.status_code == 403


async def test_cross_tenant_isolation_and_project_role_override(client: AsyncClient) -> None:
    alice = await _register_user(client, "alice@nexus.dev", "Alice")
    bob = await _register_user(client, "bob@nexus.dev", "Bob")

    alice_h = _auth(alice["access_token"])
    bob_h = _auth(bob["access_token"])

    ws1 = (
        await client.post("/api/v1/workspaces", headers=alice_h, json={"name": "Alice WS"})
    ).json()
    ws2 = (
        await client.post("/api/v1/workspaces", headers=bob_h, json={"name": "Bob WS"})
    ).json()

    p1 = (
        await client.post(
            f"/api/v1/workspaces/{ws1['id']}/projects",
            headers=alice_h,
            json={"name": "Alice Secret Project"},
        )
    ).json()
    p2 = (
        await client.post(
            f"/api/v1/workspaces/{ws2['id']}/projects",
            headers=bob_h,
            json={"name": "Bob Secret Project"},
        )
    ).json()

    # Bob cannot access Alice's workspace or project
    assert (
        await client.get(f"/api/v1/workspaces/{ws1['id']}", headers=bob_h)
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/workspaces/{ws1['id']}/projects", headers=bob_h)
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/workspaces/{ws1['id']}/projects/{p1['id']}", headers=bob_h)
    ).status_code == 403
    assert (
        await client.delete(f"/api/v1/workspaces/{ws1['id']}/projects/{p1['id']}", headers=bob_h)
    ).status_code == 403

    # Alice cannot reference Bob's project ID under Alice's workspace URL
    cross_lookup = await client.get(
        f"/api/v1/workspaces/{ws1['id']}/projects/{p2['id']}",
        headers=alice_h,
    )
    assert cross_lookup.status_code == 404

    # Alice adds Bob to ws1 as viewer, then grants Bob project-level 'developer' override on p1
    add_bob = await client.post(
        f"/api/v1/workspaces/{ws1['id']}/members",
        headers=alice_h,
        json={"email": "bob@nexus.dev", "role_slug": "viewer"},
    )
    assert add_bob.status_code == 201

    roles = (
        await client.get(f"/api/v1/workspaces/{ws1['id']}/roles", headers=alice_h)
    ).json()
    dev_role = next(r for r in roles if r["slug"] == "developer")

    override = await client.put(
        f"/api/v1/workspaces/{ws1['id']}/projects/{p1['id']}/members/{bob['user']['id']}/role",
        headers=alice_h,
        json={"role_id": dev_role["id"]},
    )
    assert override.status_code == 200
    assert override.json()["role_slug"] == "developer"

    # Bob can now update p1 (developer has projects.write), while still unable to create new projects at workspace level
    bob_update_p1 = await client.patch(
        f"/api/v1/workspaces/{ws1['id']}/projects/{p1['id']}",
        headers=bob_h,
        json={"description": "Project-level override works"},
    )
    assert bob_update_p1.status_code == 200

    bob_create_ws_proj = await client.post(
        f"/api/v1/workspaces/{ws1['id']}/projects",
        headers=bob_h,
        json={"name": "Should Fail"},
    )
    assert bob_create_ws_proj.status_code == 403
