import uuid
from datetime import datetime

from sqlalchemy import delete, func, select

from app.db.repository import TenantRepository
from app.modules.logs.models import KubernetesEventRecord, LogCollectionStatus, LogEntry


class LogsTenantRepository(TenantRepository[LogEntry]):
    """Tenant-isolated repository for logs, Kubernetes events, and collection status."""

    model = LogEntry

    async def get_existing_log_fingerprints(
        self, project_id: uuid.UUID, fingerprints: list[str]
    ) -> set[str]:
        if not fingerprints:
            return set()
        res = await self.session.execute(
            select(LogEntry.fingerprint).where(
                LogEntry.workspace_id == self.workspace_id,
                LogEntry.project_id == project_id,
                LogEntry.fingerprint.in_(fingerprints),
            )
        )
        return set(res.scalars().all())

    async def get_existing_event_fingerprints(
        self, project_id: uuid.UUID, fingerprints: list[str]
    ) -> set[str]:
        if not fingerprints:
            return set()
        res = await self.session.execute(
            select(KubernetesEventRecord.fingerprint).where(
                KubernetesEventRecord.workspace_id == self.workspace_id,
                KubernetesEventRecord.project_id == project_id,
                KubernetesEventRecord.fingerprint.in_(fingerprints),
            )
        )
        return set(res.scalars().all())

    async def search_logs(
        self,
        project_id: uuid.UUID,
        *,
        severity: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        namespace: str | None = None,
        pod: str | None = None,
        container: str | None = None,
        source: str | None = None,
        correlation_id: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[LogEntry], int]:
        base = self.scoped_select().where(LogEntry.project_id == project_id)
        if severity:
            base = base.where(LogEntry.severity == severity.upper())
        if start_time is not None:
            base = base.where(LogEntry.timestamp >= start_time)
        if end_time is not None:
            base = base.where(LogEntry.timestamp <= end_time)
        if namespace is not None:
            base = base.where(LogEntry.namespace == namespace)
        if pod:
            base = base.where(LogEntry.pod_name == pod)
        if container:
            base = base.where(LogEntry.container_name == container)
        if source:
            base = base.where(LogEntry.source == source)
        if correlation_id:
            base = base.where(LogEntry.correlation_id == correlation_id)
        if q:
            base = base.where(LogEntry.message.ilike(f"%{q}%"))

        total_res = await self.session.execute(
            select(func.count()).select_from(base.subquery())
        )
        total = int(total_res.scalar_one())
        rows = (
            await self.session.execute(
                base.order_by(LogEntry.timestamp.desc()).limit(limit).offset(offset)
            )
        ).scalars().all()
        return list(rows), total

    async def get_log_by_id(self, project_id: uuid.UUID, log_id: uuid.UUID) -> LogEntry | None:
        res = await self.session.execute(
            self.scoped_select().where(
                LogEntry.project_id == project_id,
                LogEntry.id == log_id,
            )
        )
        return res.scalar_one_or_none()

    async def search_events(
        self,
        project_id: uuid.UUID,
        *,
        event_type: str | None = None,
        reason: str | None = None,
        namespace: str | None = None,
        resource_name: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[KubernetesEventRecord], int]:
        base = select(KubernetesEventRecord).where(
            KubernetesEventRecord.workspace_id == self.workspace_id,
            KubernetesEventRecord.project_id == project_id,
        )
        if event_type:
            base = base.where(KubernetesEventRecord.event_type == event_type)
        if reason:
            base = base.where(KubernetesEventRecord.reason == reason)
        if namespace is not None:
            base = base.where(KubernetesEventRecord.namespace == namespace)
        if resource_name:
            base = base.where(KubernetesEventRecord.involved_name == resource_name)
        if q:
            base = base.where(KubernetesEventRecord.message.ilike(f"%{q}%"))

        total_res = await self.session.execute(
            select(func.count()).select_from(base.subquery())
        )
        total = int(total_res.scalar_one())
        rows = (
            await self.session.execute(
                base.order_by(KubernetesEventRecord.last_observed_at.desc())
                .limit(limit)
                .offset(offset)
            )
        ).scalars().all()
        return list(rows), total

    async def get_status_counts(self, project_id: uuid.UUID) -> tuple[int, int]:
        logs_count = (
            await self.session.execute(
                select(func.count(LogEntry.id)).where(
                    LogEntry.workspace_id == self.workspace_id,
                    LogEntry.project_id == project_id,
                )
            )
        ).scalar_one()
        events_count = (
            await self.session.execute(
                select(func.count(KubernetesEventRecord.id)).where(
                    KubernetesEventRecord.workspace_id == self.workspace_id,
                    KubernetesEventRecord.project_id == project_id,
                )
            )
        ).scalar_one()
        return int(logs_count or 0), int(events_count or 0)

    async def list_collection_statuses(
        self, project_id: uuid.UUID, limit: int = 20
    ) -> list[LogCollectionStatus]:
        res = await self.session.execute(
            select(LogCollectionStatus)
            .where(
                LogCollectionStatus.workspace_id == self.workspace_id,
                LogCollectionStatus.project_id == project_id,
            )
            .order_by(LogCollectionStatus.collected_at.desc())
            .limit(limit)
        )
        return list(res.scalars().all())

    async def prune_before(self, project_id: uuid.UUID, cutoff: datetime) -> dict[str, int]:
        logs_res = await self.session.execute(
            delete(LogEntry).where(
                LogEntry.workspace_id == self.workspace_id,
                LogEntry.project_id == project_id,
                LogEntry.timestamp < cutoff,
            )
        )
        events_res = await self.session.execute(
            delete(KubernetesEventRecord).where(
                KubernetesEventRecord.workspace_id == self.workspace_id,
                KubernetesEventRecord.project_id == project_id,
                KubernetesEventRecord.last_observed_at < cutoff,
            )
        )
        return {
            "logs_pruned": int(logs_res.rowcount or 0),
            "events_pruned": int(events_res.rowcount or 0),
        }
