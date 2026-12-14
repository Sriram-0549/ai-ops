import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from pydantic import SecretStr

from app.client import ConnectorApiClient
from app.config import ConnectorSettings
from app.runner import ConnectorRunner
from app.state import RuntimeStatus
from security.credentials import CredentialStore


async def test_connector_enrollment_heartbeat_rotation_and_revocation(tmp_path: Path) -> None:
    state = {"revoked": False, "transient_failures": 1, "enrolled_count": 0}
    expires = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/connectors/enroll":
            state["enrolled_count"] += 1
            return httpx.Response(
                200,
                json={
                    "connector_id": "11111111-1111-1111-1111-111111111111",
                    "workspace_id": "22222222-2222-2222-2222-222222222222",
                    "project_id": "33333333-3333-3333-3333-333333333333",
                    "access_token": f"nx_conn_token_{state['enrolled_count']}",
                    "token_prefix": "nx_conn_token",
                    "expires_at": expires,
                    "heartbeat_interval_seconds": 15,
                    "ws_path": "/api/v1/connectors/ws",
                },
            )

        if request.url.path == "/api/v1/connectors/heartbeat":
            if state["revoked"]:
                return httpx.Response(
                    401,
                    json={"error": {"code": "CONNECTOR_TOKEN_REVOKED", "message": "Revoked"}},
                )
            if state["transient_failures"] > 0:
                state["transient_failures"] -= 1
                return httpx.Response(
                    503,
                    json={"error": {"code": "TEMP_UNAVAILABLE", "message": "Try again"}},
                )
            return httpx.Response(
                200,
                json={
                    "connector_id": "11111111-1111-1111-1111-111111111111",
                    "status": "connected",
                    "last_heartbeat_at": datetime.now(timezone.utc).isoformat(),
                    "server_time": datetime.now(timezone.utc).isoformat(),
                },
            )

        if request.url.path == "/api/v1/connectors/inventory":
            return httpx.Response(
                200,
                json={
                    "accepted": True,
                    "connector_id": "11111111-1111-1111-1111-111111111111",
                    "project_id": "33333333-3333-3333-3333-333333333333",
                    "discovery_status": "unavailable",
                    "received_at": datetime.now(timezone.utc).isoformat(),
                },
            )

        if request.url.path == "/api/v1/connectors/events":
            return httpx.Response(
                200,
                json={
                    "accepted": True,
                    "ingested": 0,
                    "duplicates_skipped": 0,
                    "discovery_status": "unavailable",
                    "received_at": datetime.now(timezone.utc).isoformat(),
                },
            )

        return httpx.Response(404)

    settings = ConnectorSettings(
        api_url="http://localhost:8000",
        allow_insecure_local_dev=True,
        bootstrap_token=SecretStr("nx_boot_initial_token_123456"),
        credential_store_path=tmp_path / "creds.json",
        allowed_namespaces=["app-prod"],
        heartbeat_interval_seconds=5,
        reconnect_base_seconds=0.1,
    )
    api_client = ConnectorApiClient(settings, transport=httpx.MockTransport(handler))
    store = CredentialStore(settings.credential_store_path)
    runner = ConnectorRunner(
        settings,
        api_client=api_client,
        credential_store=store,
    )

    # 1. Enroll
    cred = await runner.ensure_enrolled()
    assert cred is not None
    assert cred.access_token == "nx_conn_token_1"
    assert store.load() is not None

    # 2. First heartbeat hits transient 503 -> state becomes DISCONNECTED, keeps running
    cred_after_503 = await runner.run_once(cred)
    assert cred_after_503 is not None
    assert runner.state.status == RuntimeStatus.DISCONNECTED
    assert runner.state.consecutive_failures == 1

    # 3. Next heartbeat succeeds -> state becomes CONNECTED
    cred_ok = await runner.run_once(cred)
    assert cred_ok is not None
    assert runner.state.status == RuntimeStatus.CONNECTED
    assert runner.state.consecutive_failures == 0

    # 4. Credential rotation: simulate revocation + new bootstrap token
    state["revoked"] = True
    runner.settings = settings.model_copy(
        update={"bootstrap_token": SecretStr("nx_boot_rotated_token_789012")}
    )
    rotated_cred = await runner.run_once(cred_ok)
    assert rotated_cred is not None
    assert rotated_cred.access_token == "nx_conn_token_2"

    # 5. Revocation without new bootstrap token -> clears store and marks REVOKED
    revoked_result = await runner.run_once(rotated_cred)
    assert revoked_result is None
    assert runner.state.status == RuntimeStatus.REVOKED
    assert store.load() is None


async def test_connector_graceful_shutdown(tmp_path: Path) -> None:
    settings = ConnectorSettings(
        api_url="https://nexus.internal",
        credential_store_path=tmp_path / "creds.json",
    )
    runner = ConnectorRunner(settings)

    async def stop_soon():
        await asyncio.sleep(0.05)
        runner.request_shutdown()

    stopper = asyncio.create_task(stop_soon())
    await runner.run_forever()
    await stopper
    assert runner.state.status == RuntimeStatus.STOPPED
