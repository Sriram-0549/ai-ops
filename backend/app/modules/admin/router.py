import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.modules.admin.schemas import (
    MemberStatusOut,
    MemberStatusUpdateRequest,
    SystemHealthOut,
    WorkspaceConfigOut,
    WorkspaceConfigUpdate,
)
from app.modules.admin.service import AdminService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

router = APIRouter(
    prefix="/workspaces/{workspace_id}/admin",
    tags=["Administration"],
)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None) or request.headers.get("X-Request-ID")


@router.get("/health", response_model=SystemHealthOut)
async def get_admin_system_health(
    workspace_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("security.read")),
    session: AsyncSession = Depends(get_db_session),
) -> SystemHealthOut:
    """Return system health and integration configuration status (no secrets)."""
    return await AdminService(session, workspace_id).get_system_health()


@router.get("/config", response_model=WorkspaceConfigOut)
async def get_workspace_config(
    workspace_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("security.read")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceConfigOut:
    """Retrieve workspace governance, notification, and retention settings."""
    return await AdminService(session, workspace_id).get_or_create_config()


@router.patch("/config", response_model=WorkspaceConfigOut)
async def update_workspace_config(
    workspace_id: uuid.UUID,
    payload: WorkspaceConfigUpdate,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("security.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceConfigOut:
    """Update workspace configuration and record an admin_config audit entry."""
    return await AdminService(session, workspace_id).update_config(
        payload=payload,
        actor_user_id=ctx.user.id,
        correlation_id=_correlation_id(request),
    )


@router.patch("/members/{member_id}/status", response_model=MemberStatusOut)
async def update_member_status(
    workspace_id: uuid.UUID,
    member_id: uuid.UUID,
    payload: MemberStatusUpdateRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("members.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> MemberStatusOut:
    """Suspend or reactivate a workspace member and record a security_event audit entry."""
    return await AdminService(session, workspace_id).update_member_status(
        member_id=member_id,
        new_status=payload.status,
        actor_user_id=ctx.user.id,
        correlation_id=_correlation_id(request),
    )
