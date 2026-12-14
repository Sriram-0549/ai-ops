import uuid

from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.admin.models import WorkspaceConfiguration
from app.modules.admin.schemas import (
    MemberStatusOut,
    SystemHealthOut,
    WorkspaceConfigOut,
    WorkspaceConfigUpdate,
)
from app.modules.audit.service import AuditService
from app.modules.workspaces.models import WorkspaceMember

settings = get_settings()


async def get_effective_workspace_config(
    session: AsyncSession, workspace_id: uuid.UUID
) -> WorkspaceConfiguration | None:
    stmt = select(WorkspaceConfiguration).where(
        WorkspaceConfiguration.workspace_id == workspace_id
    )
    return (await session.execute(stmt)).scalar_one_or_none()


class AdminService:
    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.audit = AuditService(session, workspace_id)

    async def get_system_health(self) -> SystemHealthOut:
        db_ok = False
        dialect = "unknown"
        try:
            await self.session.execute(text("SELECT 1"))
            db_ok = True
            bind = self.session.get_bind()
            if bind is not None:
                dialect = bind.dialect.name
        except Exception:
            db_ok = False

        return SystemHealthOut(
            environment=settings.nexus_env,
            database_connected=db_ok,
            database_dialect=dialect,
            redis_configured=bool(settings.redis_url),
            ai_provider_configured=bool(
                getattr(settings, "ai_provider", "") and getattr(settings, "ai_api_key", "")
            ),
            prometheus_configured=bool(getattr(settings, "prometheus_url", "")),
            loki_configured=bool(getattr(settings, "loki_url", "")),
            rate_limiting_enabled=bool(settings.rate_limit_enabled),
            default_approval_ttl_minutes=settings.approval_default_ttl_minutes,
            prevent_self_approval=settings.approval_prevent_self_approval,
        )

    async def get_or_create_config(self) -> WorkspaceConfigOut:
        stmt = select(WorkspaceConfiguration).where(
            WorkspaceConfiguration.workspace_id == self.workspace_id
        )
        cfg = (await self.session.execute(stmt)).scalar_one_or_none()
        if cfg is None:
            cfg = WorkspaceConfiguration(
                workspace_id=self.workspace_id,
                approval_ttl_minutes=settings.approval_default_ttl_minutes,
                prevent_self_approval=settings.approval_prevent_self_approval,
                incident_auto_create=settings.incidents_auto_create_from_alerts,
                incident_auto_resolve=settings.incidents_auto_resolve_on_alert_clear,
                notify_on_incident=True,
                notify_on_approval=True,
                audit_retention_days=90,
            )
            self.session.add(cfg)
            await self.session.commit()
            await self.session.refresh(cfg)
        return WorkspaceConfigOut.model_validate(cfg)

    async def update_config(
        self,
        *,
        payload: WorkspaceConfigUpdate,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> WorkspaceConfigOut:
        stmt = select(WorkspaceConfiguration).where(
            WorkspaceConfiguration.workspace_id == self.workspace_id
        )
        cfg = (await self.session.execute(stmt)).scalar_one_or_none()
        if cfg is None:
            cfg = WorkspaceConfiguration(workspace_id=self.workspace_id)
            self.session.add(cfg)

        changes: dict[str, object] = {}
        for field_name, val in payload.model_dump(exclude_none=True).items():
            setattr(cfg, field_name, val)
            changes[field_name] = val
        cfg.updated_by = actor_user_id

        self.audit.add_record(
            category="admin_config",
            event_type="workspace_config_updated",
            actor_type="user",
            actor_id=str(actor_user_id),
            target_type="workspace_configuration",
            target_id=str(self.workspace_id),
            correlation_id=correlation_id,
            summary="Updated workspace governance and notification configuration.",
            metadata={"changes": changes},
        )
        await self.session.commit()
        await self.session.refresh(cfg)
        return WorkspaceConfigOut.model_validate(cfg)

    async def update_member_status(
        self,
        *,
        member_id: uuid.UUID,
        new_status: str,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> MemberStatusOut:
        stmt = select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == self.workspace_id,
            WorkspaceMember.id == member_id,
        )
        member = (await self.session.execute(stmt)).scalar_one_or_none()
        if member is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workspace member not found",
            )
        if member.user_id == actor_user_id and new_status == "suspended":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Administrators cannot suspend their own workspace membership",
            )

        old_status = member.status
        member.status = new_status
        self.audit.add_record(
            category="security_event",
            event_type="member_status_changed",
            actor_type="user",
            actor_id=str(actor_user_id),
            target_type="workspace_member",
            target_id=str(member.id),
            correlation_id=correlation_id,
            summary=f"Changed workspace member status from '{old_status}' to '{new_status}'.",
            metadata={
                "target_user_id": str(member.user_id),
                "old_status": old_status,
                "new_status": new_status,
            },
        )
        await self.session.commit()
        await self.session.refresh(member)
        return MemberStatusOut(
            id=member.id,
            workspace_id=member.workspace_id,
            user_id=member.user_id,
            status=member.status,
        )
