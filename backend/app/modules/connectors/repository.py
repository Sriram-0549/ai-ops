import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import TenantRepository
from app.modules.connectors.models import Connector, ConnectorEvent, ConnectorToken


class ConnectorTenantRepository(TenantRepository[Connector]):
    """Tenant-isolated repository for workspace/project connectors."""

    model = Connector

    async def list_for_project(
        self, project_id: uuid.UUID, include_inactive: bool = True
    ) -> list[Connector]:
        stmt = self.scoped_select().where(Connector.project_id == project_id)
        if not include_inactive:
            stmt = stmt.where(Connector.is_active.is_(True))
        stmt = stmt.order_by(Connector.created_at.desc())
        res = await self.session.execute(stmt)
        return list(res.scalars().all())

    async def get_by_id(
        self, project_id: uuid.UUID, connector_id: uuid.UUID
    ) -> Connector | None:
        res = await self.session.execute(
            self.scoped_select().where(
                Connector.project_id == project_id,
                Connector.id == connector_id,
            )
        )
        return res.scalar_one_or_none()

    async def get_by_name(self, project_id: uuid.UUID, name: str) -> Connector | None:
        res = await self.session.execute(
            self.scoped_select().where(
                Connector.project_id == project_id,
                Connector.name == name,
            )
        )
        return res.scalar_one_or_none()

    async def list_events(
        self, connector_id: uuid.UUID, limit: int = 50
    ) -> list[ConnectorEvent]:
        res = await self.session.execute(
            select(ConnectorEvent)
            .where(
                ConnectorEvent.workspace_id == self.workspace_id,
                ConnectorEvent.connector_id == connector_id,
            )
            .order_by(ConnectorEvent.created_at.desc())
            .limit(limit)
        )
        return list(res.scalars().all())

    async def get_latest_active_token(
        self, connector_id: uuid.UUID
    ) -> ConnectorToken | None:
        res = await self.session.execute(
            select(ConnectorToken)
            .where(
                ConnectorToken.workspace_id == self.workspace_id,
                ConnectorToken.connector_id == connector_id,
                ConnectorToken.revoked_at.is_(None),
            )
            .order_by(ConnectorToken.created_at.desc())
            .limit(1)
        )
        return res.scalar_one_or_none()

    async def revoke_all_tokens(
        self, connector_id: uuid.UUID, revoked_at: datetime, revoked_by: uuid.UUID | None
    ) -> None:
        await self.session.execute(
            update(ConnectorToken)
            .where(
                ConnectorToken.workspace_id == self.workspace_id,
                ConnectorToken.connector_id == connector_id,
                ConnectorToken.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at, revoked_by=revoked_by)
        )


class ConnectorWireRepository:
    """Repository for connector-authenticated wire endpoints."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_token_by_hash(self, token_hash: str) -> ConnectorToken | None:
        res = await self.session.execute(
            select(ConnectorToken).where(ConnectorToken.token_hash == token_hash)
        )
        return res.scalar_one_or_none()

    async def get_connector_by_id(self, connector_id: uuid.UUID) -> Connector | None:
        res = await self.session.execute(
            select(Connector).where(Connector.id == connector_id)
        )
        return res.scalar_one_or_none()
