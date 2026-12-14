import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient

from app.db.session import get_db_session
from app.modules.logs.service import LogsService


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
        await client.post("/api/v1/workspaces", headers=headers, json={"name": "Logs WS"})
    ).json()
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws['id']}/projects",
            headers=headers,
            json={"name": "Logs Cluster", "primary_namespace": "app-prod"},
        )
    ).json()
    conn = (
        await client.post(
            f"/api/v1/workspaces/{ws['id']}/projects/{proj['id']}/connectors",
            headers=headers,
            json={"name": "logs-agent", "connector_type": "kubernetes"},
        )
    ).json()
    enroll = (
        await client.post(
            "/api/v1/connectors/enroll",
            json={"bootstrap_token": conn["bootstrap_token"], "agent_version": "0.1.0"},
        )
    ).json()
    return ws["id"], proj["id"], conn["connector"]["id"], enroll["access_token"]


async def test_logs_and_events_ingestion_redaction_search_and_retention(
    client: AsyncClient, test_app
) -> None:
    app, _settings = test_app
    owner = await _register_user(client, "logs-owner@nexus.dev", "Logs Owner")
    stranger = await _register_user(client, "logs-stranger@nexus.dev", "Stranger")
    owner_h = _auth(owner["access_token"])
    stranger_h = _auth(stranger["access_token"])

    ws_id, proj_id, conn_id, conn_tok = await _setup_project_and_connector(client, owner_h)
    conn_h = {"Authorization": f"Bearer {conn_tok}", "X-Connector-Id": conn_id}
    now = datetime.now(timezone.utc)

    # Invalid connector token rejected
    bad_auth = await client.post(
        "/api/v1/connectors/logs",
        headers={"Authorization": "Bearer nx_conn_invalid"},
        json={
            "connector_id": conn_id,
            "project_id": proj_id,
            "collected_at": now.isoformat(),
            "logs": [
                {"timestamp": now.isoformat(), "severity": "INFO", "message": "hello"}
            ],
        },
    )
    assert bad_auth.status_code == 401

    # Oversized batch (>500) rejected with 422
    oversized = await client.post(
        "/api/v1/connectors/logs",
        headers=conn_h,
        json={
            "connector_id": conn_id,
            "project_id": proj_id,
            "collected_at": now.isoformat(),
            "logs": [
                {"timestamp": now.isoformat(), "severity": "INFO", "message": f"m{i}"}
                for i in range(501)
            ],
        },
    )
    assert oversized.status_code == 422

    # Project scope mismatch rejected with 403
    wrong_proj = await client.post(
        "/api/v1/connectors/logs",
        headers=conn_h,
        json={
            "connector_id": conn_id,
            "project_id": ws_id,
            "collected_at": now.isoformat(),
            "logs": [{"timestamp": now.isoformat(), "severity": "INFO", "message": "x"}],
        },
    )
    assert wrong_proj.status_code == 403

    # Ingest logs with secrets -> secrets must be redacted before storage
    old_ts = (now - timedelta(days=30)).isoformat()
    log_payload = {
        "connector_id": conn_id,
        "project_id": proj_id,
        "source": "kubernetes",
        "collected_at": now.isoformat(),
        "logs": [
            {
                "timestamp": now.isoformat(),
                "severity": "ERROR",
                "namespace": "app-prod",
                "pod_name": "api-0",
                "container_name": "api",
                "correlation_id": "corr-123",
                "message": "Auth failed Bearer secret.jwt.token password=SuperSecret123",
                "attributes": {"token": "raw_secret", "env": "prod"},
            },
            {
                "timestamp": (now - timedelta(minutes=2)).isoformat(),
                "severity": "INFO",
                "namespace": "app-prod",
                "pod_name": "worker-0",
                "message": "Worker started successfully",
            },
            {
                "timestamp": old_ts,
                "severity": "WARNING",
                "namespace": "app-prod",
                "pod_name": "api-0",
                "message": "Old log to be pruned by retention",
            },
        ],
    }
    ing1 = await client.post("/api/v1/connectors/logs", headers=conn_h, json=log_payload)
    assert ing1.status_code == 200
    assert ing1.json()["ingested"] == 3
    assert ing1.json()["duplicates_skipped"] == 0

    # Duplicate batch skipped cleanly
    ing_dup = await client.post("/api/v1/connectors/logs", headers=conn_h, json=log_payload)
    assert ing_dup.status_code == 200
    assert ing_dup.json()["ingested"] == 0
    assert ing_dup.json()["duplicates_skipped"] == 3

    # Ingest Kubernetes events
    ev_payload = {
        "connector_id": conn_id,
        "project_id": proj_id,
        "collected_at": now.isoformat(),
        "discovery_status": "collected",
        "events": [
            {
                "event_type": "Warning",
                "reason": "BackOff",
                "message": "Back-off restarting failed container api",
                "namespace": "app-prod",
                "involved_kind": "Pod",
                "involved_name": "api-0",
                "count": 3,
                "last_observed_at": now.isoformat(),
            }
        ],
    }
    ev_res = await client.post("/api/v1/connectors/events", headers=conn_h, json=ev_payload)
    assert ev_res.status_code == 200
    assert ev_res.json()["ingested"] == 1

    # Search logs: verify redaction, severity filter, search filter, pagination
    err_logs = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/logs?severity=ERROR&q=Auth",
            headers=owner_h,
        )
    ).json()
    assert err_logs["total"] == 1
    stored_msg = err_logs["items"][0]["message"]
    assert "SuperSecret123" not in stored_msg
    assert "secret.jwt.token" not in stored_msg
    assert "[REDACTED]" in stored_msg
    assert err_logs["items"][0]["attributes_json"]["token"] == "[REDACTED]"
    assert err_logs["items"][0]["is_untrusted"] is True

    # Pagination
    page1 = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/logs?limit=1&offset=0",
            headers=owner_h,
        )
    ).json()
    assert page1["total"] == 3
    assert len(page1["items"]) == 1

    # Search events
    ev_list = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/logs/events?event_type=Warning",
            headers=owner_h,
        )
    ).json()
    assert ev_list["total"] == 1
    assert ev_list["items"][0]["reason"] == "BackOff"

    # Loki unavailable state
    loki_res = (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/logs/loki",
            headers=owner_h,
        )
    ).json()
    assert loki_res["available"] is False

    # Workspace isolation
    assert (
        await client.get(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/logs",
            headers=stranger_h,
        )
    ).status_code == 403

    # Retention pruning removes the 30-day-old log
    override_db = app.dependency_overrides[get_db_session]
    async for db_sess in override_db():
        pruned = await LogsService(db_sess, uuid.UUID(ws_id)).enforce_retention(
            uuid.UUID(proj_id), retention_days=14
        )
        assert pruned["logs_pruned"] == 1
        break
