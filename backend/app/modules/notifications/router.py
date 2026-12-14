import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.modules.notifications.schemas import (
    NotificationListOut,
    NotificationOut,
    UnreadCountOut,
)
from app.modules.notifications.service import NotificationService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

router = APIRouter(
    prefix="/workspaces/{workspace_id}/notifications",
    tags=["Notifications"],
)


@router.get("/unread-count", response_model=UnreadCountOut)
async def get_unread_count(
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission("dashboard.read")),
    session: AsyncSession = Depends(get_db_session),
) -> UnreadCountOut:
    """Return unread notification count for the current user in this workspace."""
    count = await NotificationService(session, workspace_id).get_unread_count(ctx.user.id)
    return UnreadCountOut(unread_count=count)


@router.get("", response_model=NotificationListOut)
async def list_notifications(
    workspace_id: uuid.UUID,
    notification_type: str | None = Query(default=None),
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: WorkspaceContext = Depends(require_permission("dashboard.read")),
    session: AsyncSession = Depends(get_db_session),
) -> NotificationListOut:
    """List workspace notifications visible to the current user."""
    return await NotificationService(session, workspace_id).list_notifications(
        user_id=ctx.user.id,
        notification_type=notification_type,
        unread_only=unread_only,
        limit=limit,
        offset=offset,
    )


@router.post("/{notification_id}/read", response_model=NotificationOut)
async def mark_notification_read(
    workspace_id: uuid.UUID,
    notification_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission("dashboard.read")),
    session: AsyncSession = Depends(get_db_session),
) -> NotificationOut:
    """Mark a single notification as read."""
    rec = await NotificationService(session, workspace_id).mark_read(notification_id, ctx.user.id)
    return NotificationOut.model_validate(rec)


@router.post("/read-all")
async def mark_all_notifications_read(
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission("dashboard.read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, int]:
    """Mark all unread notifications in this workspace as read."""
    updated = await NotificationService(session, workspace_id).mark_all_read(ctx.user.id)
    return {"marked_read": updated}
