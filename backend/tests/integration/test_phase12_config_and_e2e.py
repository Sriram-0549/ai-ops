import uuid
from datetime import timedelta
from pathlib import Path

from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import select

from alembic import command
from app.db.base import utcnow
from app.db.session import get_db_session
from app.modules.audit.models import AuditRecord


async def _reg(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123"},
    )
    assert res.status_code == 201
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_workspace_config_affects_approval_ttl_and_notifications(
    client: AsyncClient,
) -> None:
    owner = await _reg(client, "p12-owner@nexus.dev", "Owner")
    operator = await _reg(client, "p12-op@nexus.dev", "Operator")
    owner_h = _auth(owner["access_token"])
    op_h = _auth(operator["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "P12 WS"})).json()
    ws_id = ws["id"]
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Core", "primary_namespace": "app-prod"},
        )
    ).json()
    proj_id = proj["id"]

    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "p12-op@nexus.dev", "role_slug": "operator"},
    )

    # Configure short TTL (15m) and disable incident/approval notifications
    cfg_res = await client.patch(
        f"/api/v1/workspaces/{ws_id}/admin/config",
        headers=owner_h,
        json={
            "approval_ttl_minutes": 15,
            "notify_on_incident": False,
            "notify_on_approval": False,
        },
    )
    assert cfg_res.status_code == 200

    # Create incident -> should NOT emit notification when notify_on_incident=False
    inc_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/incidents",
        headers=op_h,
        json={"title": "Quiet incident", "description": "No notify", "severity": "medium"},
    )
    assert inc_res.status_code == 201

    prop = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/ai/proposals",
            headers=op_h,
            json={
                "problem_summary": "Restart pod",
                "affected_resource": {"kind": "Deployment", "name": "api", "namespace": "app-prod"},
                "proposed_action": "k8s.rollout_restart",
                "parameters": {"namespace": "app-prod", "deployment": "api"},
                "rationale": "Fix",
                "expected_result": "Ready",
                "potential_risks": "None",
            },
        )
    ).json()

    # Create approval without explicit expires_in_minutes -> uses workspace config (15m)
    before = utcnow()
    app_req = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals",
            headers=op_h,
            json={"proposal_id": prop["id"], "request_reason": "Use workspace TTL"},
        )
    ).json()
    # Verify expires_at is within ~15 minutes (less than 20 minutes from now)
    from datetime import datetime

    exp_dt = datetime.fromisoformat(app_req["expires_at"].replace("Z", "+00:00"))
    if exp_dt.tzinfo is None:
        from datetime import timezone

        exp_dt = exp_dt.replace(tzinfo=timezone.utc)
    assert (exp_dt - before).total_seconds() <= 20 * 60

    await client.post(
        f"/api/v1/workspaces/{ws_id}/projects/{proj_id}/approvals/{app_req['id']}/approve",
        headers=owner_h,
        json={"comment": "Approved"},
    )

    notifs = (
        await client.get(f"/api/v1/workspaces/{ws_id}/notifications", headers=op_h)
    ).json()
    assert notifs["total"] == 0


async def test_workspace_config_audit_retention_and_member_reactivation(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    app, _ = test_app
    owner = await _reg(client, "p12-ret-owner@nexus.dev", "Owner")
    operator = await _reg(client, "p12-ret-op@nexus.dev", "Operator")
    owner_h = _auth(owner["access_token"])
    op_h = _auth(operator["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "Ret WS"})).json()
    ws_id = ws["id"]
    op_mem = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            headers=owner_h,
            json={"email": "p12-ret-op@nexus.dev", "role_slug": "operator"},
        )
    ).json()

    # Set audit retention to 7 days
    await client.patch(
        f"/api/v1/workspaces/{ws_id}/admin/config",
        headers=owner_h,
        json={"audit_retention_days": 7},
    )

    # Suspend then reactivate operator
    susp = await client.patch(
        f"/api/v1/workspaces/{ws_id}/admin/members/{op_mem['id']}/status",
        headers=owner_h,
        json={"status": "suspended"},
    )
    assert susp.status_code == 200
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/notifications", headers=op_h)
    ).status_code == 403

    react = await client.patch(
        f"/api/v1/workspaces/{ws_id}/admin/members/{op_mem['id']}/status",
        headers=owner_h,
        json={"status": "active"},
    )
    assert react.status_code == 200
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/notifications", headers=op_h)
    ).status_code == 200

    # Backdate one audit record beyond 7 days and verify retention filtering
    db_override = app.dependency_overrides[get_db_session]
    async for db in db_override():
        rec = (
            await db.execute(
                select(AuditRecord).where(
                    AuditRecord.workspace_id == uuid.UUID(ws_id),
                    AuditRecord.event_type == "workspace_config_updated",
                )
            )
        ).scalar_one()
        rec.created_at = utcnow() - timedelta(days=10)
        await db.commit()
        break

    sum_res = (
        await client.get(f"/api/v1/workspaces/{ws_id}/audit/summary", headers=owner_h)
    ).json()
    assert sum_res["audit_retention_days"] == 7
    assert sum_res["admin_config"] == 0
    assert sum_res["security_event"] == 2


def test_clean_sqlite_alembic_migrations_from_scratch(
    tmp_path: Path, monkeypatch
) -> None:
    from app.core.config import get_settings

    db_path = tmp_path / "clean_migrate.db"
    backend_dir = Path(__file__).resolve().parents[2]
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path.as_posix()}")
    get_settings.cache_clear()
    try:
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))
        command.upgrade(cfg, "head")
    finally:
        monkeypatch.delenv("DATABASE_URL", raising=False)
        get_settings.cache_clear()
    assert db_path.exists()
