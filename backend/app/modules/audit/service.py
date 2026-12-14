import uuid
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.modules.admin.models import WorkspaceConfiguration
from app.modules.audit.models import AuditRecord
from app.modules.audit.schemas import AuditListOut, AuditSummaryOut
from app.modules.executions.adapter import redact_secrets


def _redact_metadata(value: object) -> object:
    if isinstance(value, str):
        return redact_secrets(value) or ""
    if isinstance(value, dict):
        return {str(k): _redact_metadata(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_metadata(item) for item in value]
    return value


class AuditService:
    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    def add_record(
        self,
        *,
        category: str,
        event_type: str,
        actor_type: str,
        actor_id: str | None,
        summary: str,
        project_id: uuid.UUID | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        outcome: str = "success",
        correlation_id: str | None = None,
        metadata: dict | None = None,
    ) -> AuditRecord:
        rec = AuditRecord(
            workspace_id=self.workspace_id,
            project_id=project_id,
            category=category,
            event_type=event_type,
            actor_type=actor_type,
            actor_id=actor_id,
            target_type=target_type,
            target_id=target_id,
            outcome=outcome,
            correlation_id=correlation_id,
            summary=redact_secrets(summary) or "",
            metadata_json=_redact_metadata(metadata or {}),
        )
        self.session.add(rec)
        return rec

    async def _retention_days(self) -> int:
        stmt = select(WorkspaceConfiguration.audit_retention_days).where(
            WorkspaceConfiguration.workspace_id == self.workspace_id
        )
        val = (await self.session.execute(stmt)).scalar_one_or_none()
        return int(val) if val is not None else 90

    async def list_records(
        self,
        *,
        category: str | None = None,
        event_type: str | None = None,
        outcome: str | None = None,
        actor_id: str | None = None,
        project_id: uuid.UUID | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AuditListOut:
        retention_days = await self._retention_days()
        cutoff = utcnow() - timedelta(days=retention_days)
        effective_start = max(start_time, cutoff) if start_time else cutoff
        stmt = select(AuditRecord).where(
            AuditRecord.workspace_id == self.workspace_id,
            AuditRecord.created_at >= effective_start,
        )
        if category:
            stmt = stmt.where(AuditRecord.category == category)
        if event_type:
            stmt = stmt.where(AuditRecord.event_type == event_type)
        if outcome:
            stmt = stmt.where(AuditRecord.outcome == outcome)
        if actor_id:
            stmt = stmt.where(AuditRecord.actor_id == actor_id)
        if project_id:
            stmt = stmt.where(AuditRecord.project_id == project_id)
        if end_time:
            stmt = stmt.where(AuditRecord.created_at <= end_time)
        if q:
            like = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(
                    AuditRecord.summary.ilike(like),
                    AuditRecord.event_type.ilike(like),
                )
            )

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = int((await self.session.execute(count_stmt)).scalar_one() or 0)
        rows = list(
            (
                await self.session.execute(
                    stmt.order_by(AuditRecord.created_at.desc()).offset(offset).limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return AuditListOut(items=rows, total=total, limit=limit, offset=offset)

    async def get_summary(self) -> AuditSummaryOut:
        retention_days = await self._retention_days()
        cutoff = utcnow() - timedelta(days=retention_days)
        stmt = (
            select(AuditRecord.category, func.count(AuditRecord.id))
            .where(
                AuditRecord.workspace_id == self.workspace_id,
                AuditRecord.created_at >= cutoff,
            )
            .group_by(AuditRecord.category)
        )
        rows = (await self.session.execute(stmt)).all()
        counts = {
            "total": 0,
            "user_activity": 0,
            "infrastructure_action": 0,
            "security_event": 0,
            "admin_config": 0,
        }
        for cat, cnt in rows:
            val = int(cnt or 0)
            counts["total"] += val
            if cat in counts:
                counts[cat] = val

        denied_or_failed = int(
            (
                await self.session.execute(
                    select(func.count(AuditRecord.id)).where(
                        AuditRecord.workspace_id == self.workspace_id,
                        AuditRecord.created_at >= cutoff,
                        AuditRecord.outcome.in_(["denied", "failed"]),
                    )
                )
            ).scalar_one()
            or 0
        )
        return AuditSummaryOut(
            **counts,
            denied_or_failed=denied_or_failed,
            audit_retention_days=retention_days,
        )
