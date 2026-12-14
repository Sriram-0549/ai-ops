import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.base import utcnow
from app.modules.audit.service import AuditService
from app.modules.projects.repository import ProjectTenantRepository
from app.modules.security.crypto import (
    VaultConfigurationError,
    VaultDecryptionError,
    decrypt_secret_value,
    encrypt_secret_value,
    mask_secret_hint,
    parse_master_key,
)
from app.modules.security.models import SecretEntry
from app.modules.security.repository import SecretTenantRepository
from app.modules.security.schemas import (
    SecretCreateRequest,
    SecretListOut,
    SecretMetadataOut,
    SecretRevealOut,
    SecretUpdateRequest,
    VaultStatusOut,
)


class SecretVaultService:
    def __init__(
        self,
        session: AsyncSession,
        workspace_id: uuid.UUID,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.settings = settings or get_settings()
        self.repo = SecretTenantRepository(session, workspace_id)
        self.project_repo = ProjectTenantRepository(session, workspace_id)
        self.audit = AuditService(session, workspace_id)

    def get_status(self) -> VaultStatusOut:
        try:
            parse_master_key(self.settings.nexus_master_encryption_key)
            return VaultStatusOut(
                configured=True,
                algorithm="AES-256-GCM",
                key_version=self.settings.nexus_encryption_key_version,
                error=None,
            )
        except VaultConfigurationError as exc:
            return VaultStatusOut(
                configured=False,
                algorithm="AES-256-GCM",
                key_version=self.settings.nexus_encryption_key_version,
                error=str(exc),
            )

    async def _ensure_project(self, project_id: uuid.UUID | None) -> None:
        if project_id is None:
            return
        if not await self.project_repo.get_by_id(project_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found in workspace",
            )

    async def create_secret(
        self,
        *,
        payload: SecretCreateRequest,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> SecretMetadataOut:
        await self._ensure_project(payload.project_id)
        clean_name = payload.name.strip()
        existing = await self.repo.find_by_scope_and_name(
            project_id=payload.project_id, name=clean_name
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Secret '{clean_name}' already exists in this scope",
            )

        try:
            ciphertext, nonce, key_ver = encrypt_secret_value(
                payload.value,
                raw_master_key=self.settings.nexus_master_encryption_key,
                workspace_id=self.workspace_id,
                project_id=payload.project_id,
                secret_name=clean_name,
                key_version=self.settings.nexus_encryption_key_version,
            )
        except VaultConfigurationError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

        scope = "project" if payload.project_id is not None else "workspace"
        entry = SecretEntry(
            workspace_id=self.workspace_id,
            project_id=payload.project_id,
            name=clean_name,
            scope=scope,
            description=payload.description.strip(),
            encrypted_value=ciphertext,
            nonce=nonce,
            key_version=key_ver,
            masked_hint=mask_secret_hint(payload.value),
            status="active",
            created_by=actor_user_id,
        )
        self.session.add(entry)
        await self.session.flush()

        self.audit.add_record(
            category="security_event",
            event_type="secret_created",
            actor_type="user",
            actor_id=str(actor_user_id),
            project_id=payload.project_id,
            target_type="secret_entry",
            target_id=str(entry.id),
            correlation_id=correlation_id,
            summary=f"Created encrypted {scope} secret '{clean_name}' (v{key_ver}).",
            metadata={"secret_name": clean_name, "scope": scope, "key_version": key_ver},
        )
        await self.session.commit()
        await self.session.refresh(entry)
        return SecretMetadataOut.model_validate(entry)

    async def list_secrets(
        self,
        *,
        project_id: uuid.UUID | None = None,
        include_revoked: bool = True,
    ) -> SecretListOut:
        await self._ensure_project(project_id)
        rows = await self.repo.list_secrets(
            project_id=project_id, include_revoked=include_revoked
        )
        return SecretListOut(
            items=[SecretMetadataOut.model_validate(r) for r in rows],
            total=len(rows),
        )

    async def reveal_secret(
        self,
        *,
        secret_id: uuid.UUID,
        project_id: uuid.UUID | None,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> SecretRevealOut:
        await self._ensure_project(project_id)
        entry = await self.repo.get_by_id(secret_id, project_id=project_id)
        if entry is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Secret not found",
            )
        if entry.status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Revoked secrets cannot be revealed",
            )

        try:
            plaintext = decrypt_secret_value(
                entry.encrypted_value,
                entry.nonce,
                raw_master_key=self.settings.nexus_master_encryption_key,
                workspace_id=self.workspace_id,
                project_id=entry.project_id,
                secret_name=entry.name,
                key_version=entry.key_version,
            )
        except VaultConfigurationError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        except VaultDecryptionError as exc:
            self.audit.add_record(
                category="security_event",
                event_type="secret_decryption_failed",
                actor_type="user",
                actor_id=str(actor_user_id),
                project_id=entry.project_id,
                target_type="secret_entry",
                target_id=str(entry.id),
                outcome="failed",
                correlation_id=correlation_id,
                summary=f"Secret decryption/authentication failed for '{entry.name}'.",
                metadata={"secret_name": entry.name, "key_version": entry.key_version},
            )
            await self.session.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

        now = utcnow()
        entry.last_accessed_at = now
        self.audit.add_record(
            category="security_event",
            event_type="secret_revealed",
            actor_type="user",
            actor_id=str(actor_user_id),
            project_id=entry.project_id,
            target_type="secret_entry",
            target_id=str(entry.id),
            correlation_id=correlation_id,
            summary=f"Revealed encrypted secret '{entry.name}' (v{entry.key_version}).",
            metadata={"secret_name": entry.name, "key_version": entry.key_version},
        )
        await self.session.commit()
        return SecretRevealOut(
            id=entry.id,
            workspace_id=entry.workspace_id,
            project_id=entry.project_id,
            name=entry.name,
            scope=entry.scope,
            key_version=entry.key_version,
            value=plaintext,
            revealed_at=now,
        )

    async def update_secret(
        self,
        *,
        secret_id: uuid.UUID,
        project_id: uuid.UUID | None,
        payload: SecretUpdateRequest,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> SecretMetadataOut:
        await self._ensure_project(project_id)
        entry = await self.repo.get_by_id(secret_id, project_id=project_id)
        if entry is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Secret not found",
            )
        if entry.status != "active":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Revoked secrets cannot be updated",
            )

        if payload.value is not None:
            try:
                ciphertext, nonce, key_ver = encrypt_secret_value(
                    payload.value,
                    raw_master_key=self.settings.nexus_master_encryption_key,
                    workspace_id=self.workspace_id,
                    project_id=entry.project_id,
                    secret_name=entry.name,
                    key_version=self.settings.nexus_encryption_key_version,
                )
            except VaultConfigurationError as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=str(exc),
                ) from exc
            entry.encrypted_value = ciphertext
            entry.nonce = nonce
            entry.key_version = key_ver
            entry.masked_hint = mask_secret_hint(payload.value)

        if payload.description is not None:
            entry.description = payload.description.strip()
        entry.updated_by = actor_user_id

        self.audit.add_record(
            category="security_event",
            event_type="secret_updated",
            actor_type="user",
            actor_id=str(actor_user_id),
            project_id=entry.project_id,
            target_type="secret_entry",
            target_id=str(entry.id),
            correlation_id=correlation_id,
            summary=f"Updated encrypted secret '{entry.name}'.",
            metadata={
                "secret_name": entry.name,
                "value_rotated": payload.value is not None,
                "key_version": entry.key_version,
            },
        )
        await self.session.commit()
        await self.session.refresh(entry)
        return SecretMetadataOut.model_validate(entry)

    async def revoke_secret(
        self,
        *,
        secret_id: uuid.UUID,
        project_id: uuid.UUID | None,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> SecretMetadataOut:
        await self._ensure_project(project_id)
        entry = await self.repo.get_by_id(secret_id, project_id=project_id)
        if entry is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Secret not found",
            )
        if entry.status == "revoked":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Secret is already revoked",
            )

        entry.status = "revoked"
        entry.encrypted_value = b""
        entry.nonce = b""
        entry.masked_hint = "[REVOKED]"
        entry.revoked_by = actor_user_id
        entry.revoked_at = utcnow()

        self.audit.add_record(
            category="security_event",
            event_type="secret_revoked",
            actor_type="user",
            actor_id=str(actor_user_id),
            project_id=entry.project_id,
            target_type="secret_entry",
            target_id=str(entry.id),
            correlation_id=correlation_id,
            summary=f"Revoked secret '{entry.name}' and cleared encrypted payload.",
            metadata={"secret_name": entry.name},
        )
        await self.session.commit()
        await self.session.refresh(entry)
        return SecretMetadataOut.model_validate(entry)
