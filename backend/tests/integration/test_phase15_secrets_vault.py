import base64
import os
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.db.session import get_db_session
from app.modules.security.crypto import (
    VaultConfigurationError,
    VaultDecryptionError,
    decrypt_secret_value,
    encrypt_secret_value,
)
from app.modules.security.models import SecretEntry


async def _reg(client: AsyncClient, email: str, name: str) -> dict:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword123"},
    )
    assert res.status_code == 201
    return res.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _gen_b64_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


def test_crypto_roundtrip_unique_nonces_tampering_and_missing_key() -> None:
    key = _gen_b64_key()
    ws_id = uuid.uuid4()
    proj_id = uuid.uuid4()

    ct1, n1, v1 = encrypt_secret_value(
        "super-secret-db-pass",
        raw_master_key=key,
        workspace_id=ws_id,
        project_id=proj_id,
        secret_name="DB_PASS",
        key_version=1,
    )
    ct2, n2, _ = encrypt_secret_value(
        "super-secret-db-pass",
        raw_master_key=key,
        workspace_id=ws_id,
        project_id=proj_id,
        secret_name="DB_PASS",
        key_version=1,
    )
    assert n1 != n2
    assert ct1 != ct2
    assert b"super-secret-db-pass" not in ct1

    pt = decrypt_secret_value(
        ct1,
        n1,
        raw_master_key=key,
        workspace_id=ws_id,
        project_id=proj_id,
        secret_name="DB_PASS",
        key_version=v1,
    )
    assert pt == "super-secret-db-pass"

    # Ciphertext tampering fails authentication
    tampered = bytearray(ct1)
    tampered[0] ^= 0xFF
    with pytest.raises(VaultDecryptionError):
        decrypt_secret_value(
            bytes(tampered),
            n1,
            raw_master_key=key,
            workspace_id=ws_id,
            project_id=proj_id,
            secret_name="DB_PASS",
            key_version=v1,
        )

    # Cross-tenant AAD mismatch fails authentication
    with pytest.raises(VaultDecryptionError):
        decrypt_secret_value(
            ct1,
            n1,
            raw_master_key=key,
            workspace_id=uuid.uuid4(),
            project_id=proj_id,
            secret_name="DB_PASS",
            key_version=v1,
        )

    # Missing or placeholder key fails safely
    with pytest.raises(VaultConfigurationError):
        encrypt_secret_value(
            "abc",
            raw_master_key="",
            workspace_id=ws_id,
            project_id=None,
            secret_name="X",
        )
    with pytest.raises(VaultConfigurationError):
        encrypt_secret_value(
            "abc",
            raw_master_key="CHANGE_ME_32_BYTE_BASE64_KEY",
            workspace_id=ws_id,
            project_id=None,
            secret_name="X",
        )


async def test_vault_missing_key_fails_safely_on_create(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    _app, test_settings = test_app
    test_settings.nexus_master_encryption_key = ""

    owner = await _reg(client, "v-nokey@nexus.dev", "Owner")
    owner_h = _auth(owner["access_token"])
    ws = (
        await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "NoKey WS"})
    ).json()
    ws_id = ws["id"]

    status_res = await client.get(
        f"/api/v1/workspaces/{ws_id}/security/secrets/status", headers=owner_h
    )
    assert status_res.status_code == 200
    assert status_res.json()["configured"] is False

    create_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/security/secrets",
        headers=owner_h,
        json={"name": "API_KEY", "value": "secret-val-123"},
    )
    assert create_res.status_code == 503


async def test_secret_create_list_reveal_update_revoke_and_audit(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    app, test_settings = test_app
    test_settings.nexus_master_encryption_key = _gen_b64_key()
    db_override = app.dependency_overrides[get_db_session]

    owner = await _reg(client, "v-owner@nexus.dev", "Owner")
    owner_h = _auth(owner["access_token"])
    ws = (
        await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "Vault WS"})
    ).json()
    ws_id = ws["id"]
    proj = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "Prod", "primary_namespace": "app-prod"},
        )
    ).json()
    proj_id = proj["id"]

    # Create workspace-scoped & project-scoped secrets
    ws_sec = await client.post(
        f"/api/v1/workspaces/{ws_id}/security/secrets",
        headers=owner_h,
        json={"name": "WS_PROM_TOKEN", "value": "tok_ws_secret_9876", "description": "Prom"},
    )
    assert ws_sec.status_code == 201
    ws_sec_id = ws_sec.json()["id"]
    assert ws_sec.json()["masked_hint"] == "****9876"
    assert "value" not in ws_sec.json()

    proj_sec = await client.post(
        f"/api/v1/workspaces/{ws_id}/security/secrets",
        headers=owner_h,
        json={
            "name": "PROJ_DB_PASS",
            "value": "db_pass_secret_4321",
            "project_id": proj_id,
        },
    )
    assert proj_sec.status_code == 201
    assert proj_sec.json()["scope"] == "project"

    # List returns metadata only, never plaintext
    listed = (
        await client.get(f"/api/v1/workspaces/{ws_id}/security/secrets", headers=owner_h)
    ).json()
    assert listed["total"] == 2
    assert "tok_ws_secret_9876" not in str(listed)

    # DB row stores ciphertext, not plaintext
    async for db in db_override():
        row = (
            await db.execute(select(SecretEntry).where(SecretEntry.id == uuid.UUID(ws_sec_id)))
        ).scalar_one()
        assert b"tok_ws_secret_9876" not in row.encrypted_value
        assert len(row.nonce) == 12
        old_nonce = row.nonce
        break

    # Reveal decrypts
    rev = await client.post(
        f"/api/v1/workspaces/{ws_id}/security/secrets/{ws_sec_id}/reveal",
        headers=owner_h,
    )
    assert rev.status_code == 200
    assert rev.json()["value"] == "tok_ws_secret_9876"

    # Update rotates value with fresh nonce
    upd = await client.patch(
        f"/api/v1/workspaces/{ws_id}/security/secrets/{ws_sec_id}",
        headers=owner_h,
        json={"value": "tok_ws_rotated_5555"},
    )
    assert upd.status_code == 200
    assert upd.json()["masked_hint"] == "****5555"

    async for db in db_override():
        row = (
            await db.execute(select(SecretEntry).where(SecretEntry.id == uuid.UUID(ws_sec_id)))
        ).scalar_one()
        assert row.nonce != old_nonce
        break

    # Revoke wipes encrypted payload and blocks future reveal/update
    revoked = await client.post(
        f"/api/v1/workspaces/{ws_id}/security/secrets/{ws_sec_id}/revoke",
        headers=owner_h,
    )
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"
    assert revoked.json()["masked_hint"] == "[REVOKED]"

    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/security/secrets/{ws_sec_id}/reveal",
            headers=owner_h,
        )
    ).status_code == 409

    # Audit log contains secret events with zero plaintext/ciphertext leakage
    audit_items = (
        await client.get(f"/api/v1/workspaces/{ws_id}/audit/export", headers=owner_h)
    ).json()
    event_types = {e["event_type"] for e in audit_items}
    assert {"secret_created", "secret_revealed", "secret_updated", "secret_revoked"}.issubset(
        event_types
    )
    audit_blob = str(audit_items)
    assert "tok_ws_secret_9876" not in audit_blob
    assert "tok_ws_rotated_5555" not in audit_blob


async def test_secret_rbac_and_cross_tenant_isolation(
    client: AsyncClient,
    test_app: tuple,
) -> None:
    _app, test_settings = test_app
    test_settings.nexus_master_encryption_key = _gen_b64_key()

    owner = await _reg(client, "vt-owner@nexus.dev", "Owner")
    viewer = await _reg(client, "vt-viewer@nexus.dev", "Viewer")
    stranger = await _reg(client, "vt-stranger@nexus.dev", "Stranger")
    owner_h = _auth(owner["access_token"])
    viewer_h = _auth(viewer["access_token"])
    stranger_h = _auth(stranger["access_token"])

    ws = (await client.post("/api/v1/workspaces", headers=owner_h, json={"name": "VT WS"})).json()
    ws_id = ws["id"]
    proj1 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "P1", "primary_namespace": "p1"},
        )
    ).json()
    proj2 = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/projects",
            headers=owner_h,
            json={"name": "P2", "primary_namespace": "p2"},
        )
    ).json()

    await client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_h,
        json={"email": "vt-viewer@nexus.dev", "role_slug": "viewer"},
    )

    sec = (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/security/secrets",
            headers=owner_h,
            json={"name": "P1_SECRET", "value": "p1-only-val", "project_id": proj1["id"]},
        )
    ).json()
    sec_id = sec["id"]

    # Viewer lacks security.read and security.manage
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/security/secrets", headers=viewer_h)
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/security/secrets/{sec_id}/reveal",
            headers=viewer_h,
        )
    ).status_code == 403

    # Stranger (cross-workspace) blocked
    assert (
        await client.get(f"/api/v1/workspaces/{ws_id}/security/secrets", headers=stranger_h)
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/security/secrets/{sec_id}/reveal",
            headers=stranger_h,
        )
    ).status_code == 403

    # Cross-project isolation: revealing P1 secret under P2 scope returns 404
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/security/secrets/{sec_id}/reveal?project_id={proj2['id']}",
            headers=owner_h,
        )
    ).status_code == 404
