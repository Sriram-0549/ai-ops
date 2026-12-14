import uuid

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.modules.executions.adapter import redact_secrets
from app.modules.notifications.models import NotificationRecord
from app.modules.notifications.schemas import NotificationListOut


class NotificationService:
    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    def add_notification(
        self,
        *,
        notification_type: str,
        severity: str,
        title: str,
        message: str,
        project_id: uuid.UUID | None = None,
        recipient_user_id: uuid.UUID | None = None,
        source_type: str | None = None,
        source_id: str | None = None,
    ) -> NotificationRecord:
        rec = NotificationRecord(
            workspace_id=self.workspace_id,
            project_id=project_id,
            recipient_user_id=recipient_user_id,
            notification_type=notification_type,
            severity=severity,
            title=title[:200],
            message=redact_secrets(message) or "",
            source_type=source_type,
            source_id=source_id,
            is_read=False,
        )
        self.session.add(rec)
        return rec

    def _visibility_filter(self, user_id: uuid.UUID):
        return or_(
            NotificationRecord.recipient_user_id.is_(None),
            NotificationRecord.recipient_user_id == user_id,
        )

    async def get_unread_count(self, user_id: uuid.UUID) -> int:
        stmt = select(func.count(NotificationRecord.id)).where(
            NotificationRecord.workspace_id == self.workspace_id,
            self._visibility_filter(user_id),
            NotificationRecord.is_read.is_(False),
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def list_notifications(
        self,
        *,
        user_id: uuid.UUID,
        notification_type: str | None = None,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> NotificationListOut:
        stmt = select(NotificationRecord).where(
            NotificationRecord.workspace_id == self.workspace_id,
            self._visibility_filter(user_id),
        )
        if notification_type:
            stmt = stmt.where(NotificationRecord.notification_type == notification_type)
        if unread_only:
            stmt = stmt.where(NotificationRecord.is_read.is_(False))

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = int((await self.session.execute(count_stmt)).scalar_one() or 0)
        rows = list(
            (
                await self.session.execute(
                    stmt.order_by(NotificationRecord.created_at.desc())
                    .offset(offset)
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
        unread = await self.get_unread_count(user_id)
        return NotificationListOut(
            items=rows,
            total=total,
            unread_count=unread,
            limit=limit,
            offset=offset,
        )

    async def mark_read(
        self, notification_id: uuid.UUID, user_id: uuid.UUID
    ) -> NotificationRecord:
        stmt = select(NotificationRecord).where(
            NotificationRecord.workspace_id == self.workspace_id,
            NotificationRecord.id == notification_id,
            self._visibility_filter(user_id),
        )
        rec = (await self.session.execute(stmt)).scalar_one_or_none()
        if rec is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Notification not found",
            )
        if not rec.is_read:
            rec.is_read = True
            rec.read_at = utcnow()
            await self.session.commit()
            await self.session.refresh(rec)
        return rec

    async def mark_all_read(self, user_id: uuid.UUID) -> int:
        stmt = (
            update(NotificationRecord)
            .where(
                NotificationRecord.workspace_id == self.workspace_id,
                self._visibility_filter(user_id),
                NotificationRecord.is_read.is_(False),
            )
            .values(is_read=True, read_at=utcnow())
        )
        res = await self.session.execute(stmt)
        await self.session.commit()
        return int(res.rowcount or 0)
