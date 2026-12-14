import uuid
from datetime import timedelta

from httpx import AsyncClient
from sqlalchemy import select

from app.db.base import utcnow
from app.db.session import get_db_session
from app.modules.audit.models import AuditRecord
from app.modules.audit.service import AuditService


async def _reg(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123"},
    )
    assert res.status_code == 201
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_admin_cannot_escalate_privileges_via_custom_role_or_owner_assignment(
    client: AsyncClient,
) -> None:
    owner = await _reg(client, "p13-owner@nexus.dev", "Owner")
    admin = await _reg(client, "p13-admin@nexus.dev", "Admin")
    owner_h = _auth(owner["access_token"])
    admin_h = _auth(admin["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "P13 WS"})).json()
    ws_id = ws["id"]
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Core", "primary_namespace": "app-prod"},
        )
    ).json()
    admin_mem = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            headers=owner_h,
            json={"email": "p13-admin@nexus.dev", "role_slug": "admin"},
        )
    ).json()

    # Admin cannot create a custom role granting workspaces.manage (which admin lacks)
    esc_role = await client.post(
        f"/api/v1/workspaces/{ws_id}/roles",
        headers=admin_h,
        json={
            "name": "Shadow Owner",
            "slug": "shadow-owner",
            "description": "Escalation attempt",
            "permission_codes": ["workspaces.manage", "dashboard.read"],
        },
    )
    assert esc_role.status_code == 403

    roles = (await client.get(f"/api/v1/workspaces/{ws_id}/roles", headers=admin_h)).json()
    owner_role_id = next(r["id"] for r in roles if r["slug"] == "owner")

    # Admin cannot assign owner role at workspace or project level
    esc_ws = await client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{admin_mem['id']}/role",
        headers=admin_h,
        json={"role_id": owner_role_id},
    )
    assert esc_ws.status_code == 403

    esc_proj = await client.put(
        f"/api/v1/workspaces/{ws_id}/projects/{proj['id']}/members/{admin['user']['id']}/role",
        headers=admin_h,
        json={"role_id": owner_role_id},
    )
    assert esc_proj.status_code == 403


async def test_audit_retention_applies_to_denied_counts_and_redacts_metadata(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    app, _ = test_app
    owner = await _reg(client, "p13-aud-owner@nexus.dev", "Owner")
    owner_h = _auth(owner["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "Aud WS"})).json()
    ws_id = ws["id"]

    await client.patch(
        f"/api/v1/workspaces/{ws_id}/admin/config",
        headers=owner_h,
        json={"audit_retention_days": 7},
    )

    db_override = app.dependency_overrides[get_db_session]
    async for db in db_override():
        rec = AuditService(db, uuid.UUID(ws_id)).add_record(
            category="security_event",
            event_type="auth_failed",
            actor_type="user",
            actor_id=owner["user"]["id"],
            outcome="denied",
            summary="Login failed with Bearer secret_jwt_token_123",
            metadata={"nested": {"leak": "password=SuperSecret999"}},
        )
        await db.commit()
        rec_id = rec.id
        break

    exported = (
        await client.get(f"/api/v1/workspaces/{ws_id}/audit/export", headers=owner_h)
    ).json()
    auth_ev = next(e for e in exported if e["id"] == str(rec_id))
    assert "secret_jwt_token_123" not in auth_ev["summary"]
    assert "SuperSecret999" not in str(auth_ev["metadata_json"])
    assert "[REDACTED]" in str(auth_ev["metadata_json"])

    # Backdate beyond 7 days -> excluded from denied_or_failed summary count too
    async for db in db_override():
        row = (
            await db.execute(select(AuditRecord).where(AuditRecord.id == rec_id))
        ).scalar_one()
        row.created_at = utcnow() - timedelta(days=10)
        await db.commit()
        break

    summary = (
        await client.get(f"/api/v1/workspaces/{ws_id}/audit/summary", headers=owner_h)
    ).json()
    assert summary["denied_or_failed"] == 0


async def test_invitation_cannot_be_accepted_by_wrong_email_or_reused(
    client: AsyncClient,
) -> None:
    owner = await _reg(client, "p13-inv-owner@nexus.dev", "Owner")
    invited = await _reg(client, "p13-invited@nexus.dev", "Invited")
    other = await _reg(client, "p13-other@nexus.dev", "Other")
    owner_h = _auth(owner["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "Inv WS"})).json()
    ws_id = ws["id"]

    inv = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/invitations",
            headers=owner_h,
            json={"email": "p13-invited@nexus.dev", "role_slug": "operator"},
        )
    ).json()
    token = inv["invite_token"]

    # Wrong user cannot accept
    wrong_res = await client.post(
        "/api/v1/workspaces/invitations/accept",
        headers=_auth(other["access_token"]),
        json={"token": token},
    )
    assert wrong_res.status_code == 403

    # Correct user accepts
    ok_res = await client.post(
        "/api/v1/workspaces/invitations/accept",
        headers=_auth(invited["access_token"]),
        json={"token": token},
    )
    assert ok_res.status_code == 200

    # Reuse rejected
    reuse_res = await client.post(
        "/api/v1/workspaces/invitations/accept",
        headers=_auth(invited["access_token"]),
        json={"token": token},
    )
    assert reuse_res.status_code == 404


async def test_audit_records_reject_mutation_methods_and_cross_workspace_export(
    client: AsyncClient,
) -> None:
    owner = await _reg(client, "p13-mut-owner@nexus.dev", "Owner")
    stranger = await _reg(client, "p13-mut-stranger@nexus.dev", "Stranger")
    owner_h = _auth(owner["access_token"])
    stranger_h = _auth(stranger["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "Mut WS"})).json()
    ws_id = ws["id"]

    for method in ("put", "patch", "delete"):
        res = await getattr(client, method)(f"/api/v1/workspaces/{ws_id}/audit", headers=owner_h)
        assert res.status_code == 405

    cross = await client.get(f"/api/v1/workspaces/{ws_id}/audit/export", headers=stranger_h)
    assert cross.status_code == 403
