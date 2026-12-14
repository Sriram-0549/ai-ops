import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import TenantRepository
from app.modules.security.models import SecretEntry


class SecretTenantRepository(TenantRepository[SecretEntry]):
    model = SecretEntry

    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        super().__init__(session, workspace_id)

    async def get_by_id(
        self,
        secret_id: uuid.UUID,
        *,
        project_id: uuid.UUID | None = None,
    ) -> SecretEntry | None:
        stmt = self.scoped_select().where(SecretEntry.id == secret_id)
        if project_id is not None:
            stmt = stmt.where(SecretEntry.project_id == project_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def find_by_scope_and_name(
        self,
        *,
        project_id: uuid.UUID | None,
        name: str,
    ) -> SecretEntry | None:
        stmt = self.scoped_select().where(SecretEntry.name == name)
        if project_id is None:
            stmt = stmt.where(SecretEntry.project_id.is_(None))
        else:
            stmt = stmt.where(SecretEntry.project_id == project_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_secrets(
        self,
        *,
        project_id: uuid.UUID | None = None,
        include_revoked: bool = True,
    ) -> list[SecretEntry]:
        stmt = self.scoped_select()
        if project_id is not None:
            stmt = stmt.where(SecretEntry.project_id == project_id)
        if not include_revoked:
            stmt = stmt.where(SecretEntry.status == "active")
        stmt = stmt.order_by(SecretEntry.created_at.desc())
        return list((await self.session.execute(stmt)).scalars().all())
