import uuid
from datetime import datetime

from sqlalchemy import delete, select

from app.db.repository import TenantRepository
from app.modules.monitoring.models import (
    AlertInstance,
    AlertRule,
    InfrastructureResource,
    MonitoringCollectionRecord,
    MonitoringMetric,
    ResourceInventoryHistory,
)


class MonitoringTenantRepository(TenantRepository[InfrastructureResource]):
    """Tenant-isolated repository for monitoring resources, metrics, collections, and alerts."""

    model = InfrastructureResource

    async def list_resources(
        self,
        project_id: uuid.UUID,
        *,
        resource_kind: str | None = None,
        namespace: str | None = None,
        status: str | None = None,
        include_deleted: bool = False,
    ) -> list[InfrastructureResource]:
        stmt = self.scoped_select().where(InfrastructureResource.project_id == project_id)
        if not include_deleted:
            stmt = stmt.where(InfrastructureResource.is_deleted.is_(False))
        if resource_kind:
            stmt = stmt.where(InfrastructureResource.resource_kind == resource_kind)
        if namespace is not None:
            stmt = stmt.where(InfrastructureResource.namespace == namespace)
        if status:
            stmt = stmt.where(InfrastructureResource.status == status)
        stmt = stmt.order_by(
            InfrastructureResource.resource_kind.asc(),
            InfrastructureResource.namespace.asc(),
            InfrastructureResource.name.asc(),
        )
        res = await self.session.execute(stmt)
        return list(res.scalars().all())

    async def get_resource(
        self, project_id: uuid.UUID, resource_id: uuid.UUID
    ) -> InfrastructureResource | None:
        res = await self.session.execute(
            self.scoped_select().where(
                InfrastructureResource.project_id == project_id,
                InfrastructureResource.id == resource_id,
            )
        )
        return res.scalar_one_or_none()

    async def list_connector_active_resources(
        self, project_id: uuid.UUID, connector_id: uuid.UUID
    ) -> list[InfrastructureResource]:
        res = await self.session.execute(
            self.scoped_select().where(
                InfrastructureResource.project_id == project_id,
                InfrastructureResource.connector_id == connector_id,
            )
        )
        return list(res.scalars().all())

    async def list_resource_history(
        self, project_id: uuid.UUID, resource_id: uuid.UUID | None = None, limit: int = 100
    ) -> list[ResourceInventoryHistory]:
        stmt = select(ResourceInventoryHistory).where(
            ResourceInventoryHistory.workspace_id == self.workspace_id,
            ResourceInventoryHistory.project_id == project_id,
        )
        if resource_id is not None:
            stmt = stmt.where(ResourceInventoryHistory.resource_id == resource_id)
        stmt = stmt.order_by(ResourceInventoryHistory.recorded_at.desc()).limit(limit)
        res = await self.session.execute(stmt)
        return list(res.scalars().all())

    async def list_collection_records(
        self, project_id: uuid.UUID, limit: int = 50
    ) -> list[MonitoringCollectionRecord]:
        res = await self.session.execute(
            select(MonitoringCollectionRecord)
            .where(
                MonitoringCollectionRecord.workspace_id == self.workspace_id,
                MonitoringCollectionRecord.project_id == project_id,
            )
            .order_by(MonitoringCollectionRecord.collected_at.desc())
            .limit(limit)
        )
        return list(res.scalars().all())

    async def list_metrics(
        self,
        project_id: uuid.UUID,
        *,
        metric_name: str | None = None,
        since: datetime | None = None,
        resource_name: str | None = None,
        limit: int = 500,
    ) -> list[MonitoringMetric]:
        stmt = select(MonitoringMetric).where(
            MonitoringMetric.workspace_id == self.workspace_id,
            MonitoringMetric.project_id == project_id,
        )
        if metric_name:
            stmt = stmt.where(MonitoringMetric.metric_name == metric_name)
        if since is not None:
            stmt = stmt.where(MonitoringMetric.metric_timestamp >= since)
        if resource_name:
            stmt = stmt.where(MonitoringMetric.resource_name == resource_name)
        stmt = stmt.order_by(MonitoringMetric.metric_timestamp.asc()).limit(limit)
        res = await self.session.execute(stmt)
        return list(res.scalars().all())

    async def prune_metrics_before(self, project_id: uuid.UUID, cutoff: datetime) -> int:
        res = await self.session.execute(
            delete(MonitoringMetric).where(
                MonitoringMetric.workspace_id == self.workspace_id,
                MonitoringMetric.project_id == project_id,
                MonitoringMetric.metric_timestamp < cutoff,
            )
        )
        return int(res.rowcount or 0)

    async def list_alert_rules(self, project_id: uuid.UUID) -> list[AlertRule]:
        res = await self.session.execute(
            select(AlertRule)
            .where(
                AlertRule.workspace_id == self.workspace_id,
                AlertRule.project_id == project_id,
            )
            .order_by(AlertRule.created_at.desc())
        )
        return list(res.scalars().all())

    async def get_alert_rule(
        self, project_id: uuid.UUID, rule_id: uuid.UUID
    ) -> AlertRule | None:
        res = await self.session.execute(
            select(AlertRule).where(
                AlertRule.workspace_id == self.workspace_id,
                AlertRule.project_id == project_id,
                AlertRule.id == rule_id,
            )
        )
        return res.scalar_one_or_none()

    async def list_alert_instances(
        self, project_id: uuid.UUID, *, status: str | None = None, limit: int = 100
    ) -> list[AlertInstance]:
        stmt = select(AlertInstance).where(
            AlertInstance.workspace_id == self.workspace_id,
            AlertInstance.project_id == project_id,
        )
        if status:
            stmt = stmt.where(AlertInstance.status == status)
        stmt = stmt.order_by(AlertInstance.created_at.desc()).limit(limit)
        res = await self.session.execute(stmt)
        return list(res.scalars().all())
