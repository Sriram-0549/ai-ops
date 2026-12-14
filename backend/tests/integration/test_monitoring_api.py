from datetime import datetime, timezone

import httpx
from httpx import AsyncClient

from app.db.session import get_db_session
from app.modules.monitoring.prometheus_client import PrometheusClient
from app.modules.monitoring.service import MonitoringService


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


async def _setup_project_and_connector(
    client: AsyncClient, headers: dict[str, str]
) -> tuple[str, str, str, str]:
    ws = (
        await client.post("/api/v1/workspaces", headers=headers, json={"name": "Mon WS"})
    ).json()
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws['id']}/projects",
            headers=headers,
            json={"name": "Mon Cluster", "primary_namespace": "app-prod"},
        )
    ).json()
    conn = (
        await client.post(
            f"/api/v1/workspaces/{ws['id']}/projects/{proj['id']}/connectors",
            headers=headers,
            json={"name": "mon-agent", "connector_type": "kubernetes"},
        )
    ).json()
    enroll = (
        await client.post(
            "/api/v1/connectors/enroll",
            json={"bootstrap_token": conn["bootstrap_token"], "agent_version": "0.1.0"},
        )
    ).json()
    return ws["id"], proj["id"], conn["connector"]["id"], enroll["access_token"]


async def test_monitoring_inventory_sync_history_alerts_and_isolation(
    client: AsyncClient,
) -> None:
    owner = await _register_user(client, "mon-owner@nexus.dev", "Mon Owner")
    viewer = await _register_user(client, "mon-viewer@nexus.dev", "Mon Viewer")
    stranger = await _register_user(client, "mon-stranger@nexus.dev", "Stranger")

    owner_h = _auth(owner["access_token"])
    viewer_h = _auth(viewer["access_token"])
    stranger_h = _auth(stranger["access_token"])

    ws_id, proj_id, conn_id, conn_tok = await _setup_project_and_connector(client, owner_h)
    conn_h = {"Authorization": f"Bearer {conn_tok}", "X-Connector-Id": conn_id}

    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "mon-viewer@nexus.dev", "role_slug": "viewer"},
    )

    # Viewer cannot create alert rules (RBAC)
    viewer_rule = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/alerts/rules",
        headers=viewer_h,
        json={"name": "Unauth", "condition_type": "pod_not_ready"},
    )
    assert viewer_rule.status_code == 403

    # Owner creates alert rules
    rule1 = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/alerts/rules",
        headers=owner_h,
        json={"name": "Pod Not Ready", "condition_type": "pod_not_ready", "severity": "critical"},
    )
    assert rule1.status_code == 201
    rule2 = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/alerts/rules",
        headers=owner_h,
        json={
            "name": "Pod Restarts",
            "condition_type": "excessive_pod_restarts",
            "threshold_value": 3,
            "severity": "warning",
        },
    )
    assert rule2.status_code == 201

    # Invalid inventory payload rejected (422)
    bad_inv = await client.post(
        "/api/v1/connectors/inventory",
        headers=conn_h,
        json={"source": "kubernetes"},
    )
    assert bad_inv.status_code == 422

    # 1. Initial inventory ingestion (1 unhealthy pod with 4 restarts)
    payload_1 = {
        "source": "kubernetes",
        "connector_id": conn_id,
        "project_id": proj_id,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "discovery_status": "collected",
        "cluster_info": {"connected": True, "kubernetes_version": "v1.31.1"},
        "nodes": [{"name": "node-1", "ready": True, "kubelet_version": "v1.31.1"}],
        "namespaces": [{"name": "app-prod", "phase": "Active"}],
        "pods": [
            {
                "name": "api-0",
                "namespace": "app-prod",
                "phase": "Running",
                "ready": False,
                "restart_count": 4,
            }
        ],
        "deployments": [
            {
                "name": "api",
                "namespace": "app-prod",
                "desired_replicas": 1,
                "ready_replicas": 0,
                "available_replicas": 0,
                "ready": False,
            }
        ],
        "services": [{"name": "api-svc", "namespace": "app-prod", "service_type": "ClusterIP"}],
    }
    res1 = await client.post("/api/v1/connectors/inventory", headers=conn_h, json=payload_1)
    assert res1.status_code == 200

    # Check overview & resources
    ov1 = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/overview",
            headers=viewer_h,
        )
    ).json()
    assert ov1["total_resources"] == 6
    assert ov1["critical_resources"] == 2  # pod api-0 + deployment api
    assert ov1["firing_alerts"] == 2
    assert ov1["prometheus_available"] is False

    # Metrics endpoint reports unavailable when Prometheus URL is not configured
    met_unavail = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/metrics",
            headers=viewer_h,
        )
    ).json()
    assert met_unavail["available"] is False
    assert met_unavail["cpu_series"] == []

    # 2. Re-ingest same unhealthy state -> no duplicate resources, no duplicate alerts
    res2 = await client.post("/api/v1/connectors/inventory", headers=conn_h, json=payload_1)
    assert res2.status_code == 200

    pods = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/resources?kind=pod",
            headers=viewer_h,
        )
    ).json()
    assert len(pods) == 1
    alerts = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/alerts?status=firing",
            headers=viewer_h,
        )
    ).json()
    assert len(alerts) == 2

    # 3. Pod recovers & restarts reset -> alerts auto-resolve, history records transition
    payload_2 = {
        **payload_1,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "pods": [
            {
                "name": "api-0",
                "namespace": "app-prod",
                "phase": "Running",
                "ready": True,
                "restart_count": 0,
            }
        ],
        "deployments": [
            {
                "name": "api",
                "namespace": "app-prod",
                "desired_replicas": 1,
                "ready_replicas": 1,
                "available_replicas": 1,
                "ready": True,
            }
        ],
    }
    res3 = await client.post("/api/v1/connectors/inventory", headers=conn_h, json=payload_2)
    assert res3.status_code == 200

    firing_after = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/alerts?status=firing",
            headers=viewer_h,
        )
    ).json()
    assert len(firing_after) == 0

    detail = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/resources/{pods[0]['id']}",
            headers=viewer_h,
        )
    ).json()
    assert detail["resource"]["status"] == "healthy"
    assert len(detail["history"]) >= 2

    # Cross-workspace isolation
    assert (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/monitoring/overview",
            headers=stranger_h,
        )
    ).status_code == 403


async def test_prometheus_client_mocked_response_and_validation(
    client: AsyncClient, test_app
) -> None:
    app, _settings = test_app
    owner = await _register_user(client, "prom-owner@nexus.dev", "Prom Owner")
    headers = _auth(owner["access_token"])
    ws_id, proj_id, _conn_id, _tok = await _setup_project_and_connector(client, headers)

    def prom_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "resultType": "matrix",
                    "result": [
                        {
                            "metric": {"namespace": "app-prod", "pod": "api-0"},
                            "values": [
                                [1700000000, "42.5"],
                                [1700000060, "NaN"],  # Invalid value must be filtered
                                [1700000120, "51.25"],
                            ],
                        }
                    ],
                },
            },
        )

    prom = PrometheusClient(
        base_url="http://prometheus.local:9090",
        transport=httpx.MockTransport(prom_handler),
    )

    override_db = app.dependency_overrides[get_db_session]
    async for db_sess in override_db():
        import uuid

        svc = MonitoringService(db_sess, uuid.UUID(ws_id))
        res = await svc.get_metrics(uuid.UUID(proj_id), lookback_minutes=60, prometheus_client=prom)
        assert res.available is True
        assert len(res.cpu_series) == 2
        assert res.latest_cpu_percent == 51.25
        assert len(res.memory_series) == 2
        assert res.latest_memory_percent == 51.25
        break
