from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
from pydantic import SecretStr

from adapters.kubernetes.discovery import KubernetesDiscoveryCollector
from app.client import ConnectorApiClient
from app.config import ConnectorSettings
from app.runner import ConnectorRunner
from security.credentials import CredentialStore


class MockEventK8sClient:
    def get_api_server(self) -> str:
        return "https://127.0.0.1:6443"

    def get_version(self):
        return SimpleNamespace(git_version="v1.31.1", platform="linux/amd64")

    def list_nodes(self):
        return SimpleNamespace(items=[])

    def read_namespace(self, namespace: str):
        return SimpleNamespace(
            metadata=SimpleNamespace(name=namespace),
            status=SimpleNamespace(phase="Active"),
        )

    def list_namespaced_pods(self, namespace: str):
        return SimpleNamespace(items=[])

    def list_namespaced_deployments(self, namespace: str):
        return SimpleNamespace(items=[])

    def list_namespaced_services(self, namespace: str):
        return SimpleNamespace(items=[])

    def list_namespaced_events(self, namespace: str):
        now = datetime.now(timezone.utc)
        return SimpleNamespace(
            items=[
                SimpleNamespace(
                    type="Warning",
                    reason="FailedScheduling",
                    message="0/1 nodes available",
                    metadata=SimpleNamespace(namespace=namespace),
                    involved_object=SimpleNamespace(kind="Pod", name="api-0"),
                    source=SimpleNamespace(component="default-scheduler"),
                    count=2,
                    first_timestamp=now,
                    last_timestamp=now,
                )
            ]
        )


def test_kubernetes_event_collection_respects_namespace_scope() -> None:
    collector = KubernetesDiscoveryCollector(
        connector_id="conn-1",
        project_id="proj-1",
        allowed_namespaces=["app-prod"],
        client_factory=MockEventK8sClient,
    )
    batch = collector.collect_events()
    assert batch.discovery_status == "collected"
    assert len(batch.events) == 1
    assert batch.events[0].reason == "FailedScheduling"
    assert batch.events[0].involved_name == "api-0"


async def test_connector_buffers_events_during_transient_outage(tmp_path: Path) -> None:
    state = {"fail_events": True, "events_received": 0}
    expires = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/connectors/enroll":
            return httpx.Response(
                200,
                json={
                    "connector_id": "11111111-1111-1111-1111-111111111111",
                    "workspace_id": "22222222-2222-2222-2222-222222222222",
                    "project_id": "33333333-3333-3333-3333-333333333333",
                    "access_token": "nx_conn_token_buf",
                    "token_prefix": "nx_conn_token",
                    "expires_at": expires,
                },
            )
        if request.url.path == "/api/v1/connectors/heartbeat":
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
                    "discovery_status": "collected",
                    "received_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        if request.url.path == "/api/v1/connectors/events":
            if state["fail_events"]:
                return httpx.Response(503, json={"error": {"code": "DOWN", "message": "down"}})
            state["events_received"] += 1
            return httpx.Response(
                200,
                json={
                    "accepted": True,
                    "ingested": 1,
                    "duplicates_skipped": 0,
                    "discovery_status": "collected",
                    "received_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        return httpx.Response(404)

    settings = ConnectorSettings(
        api_url="http://localhost:8000",
        allow_insecure_local_dev=True,
        bootstrap_token=SecretStr("nx_boot_buf_token_123456"),
        credential_store_path=tmp_path / "creds.json",
        allowed_namespaces=["app-prod"],
    )
    runner = ConnectorRunner(
        settings,
        api_client=ConnectorApiClient(settings, transport=httpx.MockTransport(handler)),
        credential_store=CredentialStore(settings.credential_store_path),
        k8s_client_factory=MockEventK8sClient,
    )
    cred = await runner.ensure_enrolled()
    assert cred is not None

    # First run: /events returns 503 -> batch stays buffered
    await runner.run_once(cred)
    assert len(runner.event_buffer) == 1
    assert state["events_received"] == 0

    # Backend recovers -> second run flushes both buffered and new batch
    state["fail_events"] = False
    await runner.run_once(cred)
    assert len(runner.event_buffer) == 0
    assert state["events_received"] == 2
