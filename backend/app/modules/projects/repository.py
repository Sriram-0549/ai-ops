import uuid

from app.db.repository import TenantRepository
from app.modules.projects.models import Project


class ProjectTenantRepository(TenantRepository[Project]):
    """Tenant-isolated repository for workspace projects."""

    model = Project

    async def list_projects(self, include_inactive: bool = False) -> list[Project]:
        stmt = self.scoped_select()
        if not include_inactive:
            stmt = stmt.where(Project.is_active.is_(True))
        stmt = stmt.order_by(Project.created_at.desc())
        res = await self.session.execute(stmt)
        return list(res.scalars().all())

    async def get_by_id(self, project_id: uuid.UUID) -> Project | None:
        res = await self.session.execute(self.scoped_select().where(Project.id == project_id))
        return res.scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> Project | None:
        res = await self.session.execute(self.scoped_select().where(Project.slug == slug))
        return res.scalar_one_or_none()
