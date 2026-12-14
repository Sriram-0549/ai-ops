import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select, update

from app.core.security import hash_token
from app.db.session import get_db_session
from app.modules.connectors.models import ConnectorToken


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


async def _setup_workspace_and_project(
    client: AsyncClient, headers: dict[str, str]
) -> tuple[str, str]:
    ws = (
        await client.post("/api/v1/workspaces", headers=headers, json={"name": "Infra WS"})
    ).json()
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws['id']}/projects",
            headers=headers,
            json={
                "name": "K8s Cluster",
                "environment": "prod",
                "runtime_type": "kubernetes",
                "primary_namespace": "apps-prod",
            },
        )
    ).json()
    return ws["id"], proj["id"]


async def test_connector_registration_hashing_enrollment_heartbeat_and_replay(
    client: AsyncClient, test_app
) -> None:
    app, _settings = test_app
    owner = await _register_user(client, "conn-owner@nexus.dev", "Conn Owner")
    headers = _auth(owner["access_token"])
    ws_id, proj_id = await _setup_workspace_and_project(client, headers)

    # 1. Register connector
    reg = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors",
        headers=headers,
        json={
            "name": "k8s-prod-agent",
            "connector_type": "kubernetes",
            "allowed_namespaces": ["apps-prod", "monitoring"],
            "capabilities": ["pods.read", "metrics.read"],
        },
    )
    assert reg.status_code == 201, reg.text
    reg_data = reg.json()
    connector_id = reg_data["connector"]["id"]
    boot_token = reg_data["bootstrap_token"]
    assert boot_token.startswith("nx_boot_")
    assert reg_data["connector"]["status"] == "pending"

    # Verify only SHA-256 hash is stored in DB (never plaintext)
    override_db = app.dependency_overrides[get_db_session]
    async for db_sess in override_db():
        tok_row = (
            await db_sess.execute(
                select(ConnectorToken).where(
                    ConnectorToken.connector_id == uuid.UUID(connector_id)
                )
            )
        ).scalar_one()
        assert tok_row.token_hash == hash_token(boot_token)
        assert tok_row.token_hash != boot_token
        break

    # 2. Successful enrollment
    enroll = await client.post(
        "/api/v1/connectors/enroll",
        json={
            "bootstrap_token": boot_token,
            "agent_version": "0.2.0",
            "capabilities": ["pods.read"],
        },
    )
    assert enroll.status_code == 200, enroll.text
    enroll_data = enroll.json()
    access_token = enroll_data["access_token"]
    assert access_token.startswith("nx_conn_")
    assert enroll_data["connector_id"] == connector_id
    assert enroll_data["project_id"] == proj_id

    # 3. Reuse of one-time bootstrap token is rejected
    reuse = await client.post(
        "/api/v1/connectors/enroll",
        json={"bootstrap_token": boot_token, "agent_version": "0.2.0"},
    )
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "BOOTSTRAP_TOKEN_ALREADY_USED"

    # 4. Heartbeat updates status, error tracking, and enforces replay protection
    hb_ok = await client.post(
        "/api/v1/connectors/heartbeat",
        headers={
            "Authorization": f"Bearer {access_token}",
            "X-Connector-Id": connector_id,
        },
        json={
            "project_id": proj_id,
            "agent_version": "0.2.1",
            "status": "connected",
            "nonce": "nonce-unique-1001",
        },
    )
    assert hb_ok.status_code == 200, hb_ok.text
    assert hb_ok.json()["status"] == "connected"

    # Replay with same nonce is rejected
    hb_replay = await client.post(
        "/api/v1/connectors/heartbeat",
        headers={"Authorization": f"Bearer {access_token}"},
        json={"status": "connected", "nonce": "nonce-unique-1001"},
    )
    assert hb_replay.status_code == 409
    assert hb_replay.json()["error"]["code"] == "REPLAY_DETECTED"

    # Heartbeat claiming another project is rejected (403)
    wrong_proj = await client.post(
        "/api/v1/connectors/heartbeat",
        headers={"Authorization": f"Bearer {access_token}"},
        json={"project_id": ws_id, "status": "connected"},
    )
    assert wrong_proj.status_code == 403
    assert wrong_proj.json()["error"]["code"] == "CONNECTOR_PROJECT_SCOPE_DENIED"

    # Heartbeat reporting error stores last_error
    hb_err = await client.post(
        "/api/v1/connectors/heartbeat",
        headers={"Authorization": f"Bearer {access_token}"},
        json={"status": "error", "error_message": "K8s API timeout"},
    )
    assert hb_err.status_code == 200
    detail = await client.get(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{connector_id}",
        headers=headers,
    )
    assert detail.status_code == 200
    assert detail.json()["connector"]["status"] == "error"
    assert detail.json()["connector"]["last_error"] == "K8s API timeout"
    assert len(detail.json()["events"]) >= 2


async def test_expired_bootstrap_rotation_revocation_deactivation_and_isolation(
    client: AsyncClient, test_app
) -> None:
    app, _settings = test_app
    alice = await _register_user(client, "conn-alice@nexus.dev", "Alice")
    bob = await _register_user(client, "conn-bob@nexus.dev", "Bob")
    alice_h = _auth(alice["access_token"])
    bob_h = _auth(bob["access_token"])

    ws_id, proj_id = await _setup_workspace_and_project(client, alice_h)

    # Add Bob as viewer in Alice's workspace
    add_bob = await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=alice_h,
        json={"email": "conn-bob@nexus.dev", "role_slug": "viewer"},
    )
    assert add_bob.status_code == 201

    # Viewer cannot register connector (RBAC)
    viewer_reg = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors",
        headers=bob_h,
        json={"name": "unauthorized", "connector_type": "docker"},
    )
    assert viewer_reg.status_code == 403

    # Register connector as owner, then force-expire its bootstrap token
    reg = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors",
        headers=alice_h,
        json={"name": "docker-host-1", "connector_type": "docker"},
    )
    assert reg.status_code == 201
    conn_id = reg.json()["connector"]["id"]
    expired_boot = reg.json()["bootstrap_token"]

    override_db = app.dependency_overrides[get_db_session]
    async for db_sess in override_db():
        await db_sess.execute(
            update(ConnectorToken)
            .where(ConnectorToken.token_hash == hash_token(expired_boot))
            .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=5))
        )
        await db_sess.commit()
        break

    exp_res = await client.post(
        "/api/v1/connectors/enroll",
        json={"bootstrap_token": expired_boot, "agent_version": "0.1.0"},
    )
    assert exp_res.status_code == 401
    assert exp_res.json()["error"]["code"] == "BOOTSTRAP_TOKEN_EXPIRED"

    # Rotate credentials -> issues new bootstrap token
    rot = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{conn_id}/rotate",
        headers=alice_h,
    )
    assert rot.status_code == 200
    boot2 = rot.json()["bootstrap_token"]
    enroll2 = await client.post(
        "/api/v1/connectors/enroll",
        json={"bootstrap_token": boot2, "agent_version": "0.1.0"},
    )
    assert enroll2.status_code == 200
    token2 = enroll2.json()["access_token"]

    # Rotate again -> token2 is immediately revoked
    rot2 = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{conn_id}/rotate",
        headers=alice_h,
    )
    assert rot2.status_code == 200
    hb_old = await client.post(
        "/api/v1/connectors/heartbeat",
        headers={"Authorization": f"Bearer {token2}"},
        json={"status": "connected"},
    )
    assert hb_old.status_code == 401
    assert hb_old.json()["error"]["code"] == "CONNECTOR_TOKEN_REVOKED"

    # Enroll with rotated token3, then revoke connector completely
    enroll3 = await client.post(
        "/api/v1/connectors/enroll",
        json={"bootstrap_token": rot2.json()["bootstrap_token"], "agent_version": "0.1.0"},
    )
    token3 = enroll3.json()["access_token"]

    rev = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{conn_id}/revoke",
        headers=alice_h,
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "revoked"

    hb_revoked = await client.post(
        "/api/v1/connectors/heartbeat",
        headers={"Authorization": f"Bearer {token3}"},
        json={"status": "connected"},
    )
    assert hb_revoked.status_code == 401

    # Cannot rotate a revoked connector
    rot_revoked = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{conn_id}/rotate",
        headers=alice_h,
    )
    assert rot_revoked.status_code == 400

    # Cross-workspace isolation: Bob cannot access Alice's project/connector
    bob_ws = (
        await client.post("/api/v1/workspaces", headers=bob_h, json={"name": "Bob WS"})
    ).json()
    cross = await client.get(
        f"/api/v1/workspaces/{bob_ws['id']}/projects/{proj_id}/connectors",
        headers=bob_h,
    )
    assert cross.status_code == 404

    # Deactivate and delete a second connector
    reg2 = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors",
        headers=alice_h,
        json={"name": "hybrid-agent", "connector_type": "hybrid"},
    )
    conn2_id = reg2.json()["connector"]["id"]
    deact = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{conn2_id}/deactivate",
        headers=alice_h,
    )
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False

    deleted = await client.delete(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{conn2_id}",
        headers=alice_h,
    )
    assert deleted.status_code == 204
