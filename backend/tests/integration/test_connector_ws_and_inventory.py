from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


async def _register_and_enroll(client: AsyncClient) -> tuple[str, str, str, str, str]:
    reg_user = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "ws-owner@nexus.dev",
            "full_name": "WS Owner",
            "password": "StrongPassword123",
        },
    )
    assert reg_user.status_code == 201
    headers = {"Authorization": f"Bearer {reg_user.json()['access_token']}"}

    ws = (
        await client.post("/api/v1/workspaces", headers=headers, json={"name": "WS Tenant"})
    ).json()
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws['id']}/projects",
            headers=headers,
            json={"name": "WS Project", "primary_namespace": "app-prod"},
        )
    ).json()
    conn = (
        await client.post(
            f"/api/v1/workspaces/{ws['id']}/projects/{proj['id']}/connectors",
            headers=headers,
            json={"name": "ws-agent", "connector_type": "kubernetes"},
        )
    ).json()
    enroll = (
        await client.post(
            "/api/v1/connectors/enroll",
            json={"bootstrap_token": conn["bootstrap_token"], "agent_version": "0.1.0"},
        )
    ).json()
    return (
        ws["id"],
        proj["id"],
        conn["connector"]["id"],
        enroll["access_token"],
        reg_user.json()["access_token"],
    )


async def test_connector_websocket_and_inventory_protocol(
    client: AsyncClient, test_app
) -> None:
    app, _settings = test_app
    ws_id, proj_id, conn_id, access_token, user_jwt = await _register_and_enroll(client)

    # 1. Inventory upload for authorized project succeeds
    inv_ok = await client.post(
        "/api/v1/connectors/inventory",
        headers={
            "Authorization": f"Bearer {access_token}",
            "X-Connector-Id": conn_id,
        },
        json={
            "source": "kubernetes",
            "connector_id": conn_id,
            "project_id": proj_id,
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "discovery_status": "unavailable",
            "status_reason": "No local kubeconfig",
            "nonce": "inv-nonce-0001",
        },
    )
    assert inv_ok.status_code == 200, inv_ok.text
    assert inv_ok.json()["accepted"] is True

    # 2. Inventory upload claiming unauthorized project is rejected (403)
    inv_bad = await client.post(
        "/api/v1/connectors/inventory",
        headers={"Authorization": f"Bearer {access_token}"},
        json={
            "source": "kubernetes",
            "connector_id": conn_id,
            "project_id": ws_id,
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "discovery_status": "collected",
        },
    )
    assert inv_bad.status_code == 403
    assert inv_bad.json()["error"]["code"] == "CONNECTOR_PROJECT_SCOPE_DENIED"

    # 3. WebSocket protocol tests using Starlette TestClient
    with TestClient(app) as sync_client:
        # Invalid token rejected
        with pytest.raises(WebSocketDisconnect):
            with sync_client.websocket_connect(
                "/api/v1/connectors/ws",
                headers={"Authorization": "Bearer nx_conn_invalid_token"},
            ):
                pass

        # Incorrect X-Connector-Id rejected
        with pytest.raises(WebSocketDisconnect):
            with sync_client.websocket_connect(
                "/api/v1/connectors/ws",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "X-Connector-Id": proj_id,
                },
            ):
                pass

        # Valid authenticated WebSocket + heartbeat + replay protection + clean disconnect
        with sync_client.websocket_connect(
            "/api/v1/connectors/ws",
            headers={
                "Authorization": f"Bearer {access_token}",
                "X-Connector-Id": conn_id,
            },
        ) as ws:
            ws.send_json(
                {
                    "type": "heartbeat",
                    "agent_version": "0.1.0",
                    "status": "connected",
                    "nonce": "ws-nonce-0001",
                }
            )
            ack = ws.receive_json()
            assert ack["type"] == "heartbeat.ack"
            assert ack["connector_id"] == conn_id
            assert ack["status"] == "connected"

            # Replaying same nonce closes connection with REPLAY_DETECTED error
            ws.send_json(
                {
                    "type": "heartbeat",
                    "status": "connected",
                    "nonce": "ws-nonce-0001",
                }
            )
            err_frame = ws.receive_json()
            assert err_frame["type"] == "error"
            assert err_frame["code"] == "REPLAY_DETECTED"

    # 4. Revoke connector -> subsequent WebSocket connection is rejected
    rev = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/connectors/{conn_id}/revoke",
        headers={"Authorization": f"Bearer {user_jwt}"},
    )
    assert rev.status_code == 200

    with TestClient(app) as sync_client:
        with pytest.raises(WebSocketDisconnect):
            with sync_client.websocket_connect(
                "/api/v1/connectors/ws",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "X-Connector-Id": conn_id,
                },
            ):
                pass
