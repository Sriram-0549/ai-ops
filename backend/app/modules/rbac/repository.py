import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.projects.models import Project, ProjectMember
from app.modules.rbac.models import Permission, Role, RolePermission
from app.modules.workspaces.models import WorkspaceMember


class RbacRepository:
    """Data access for roles, permissions, and effective membership permissions."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_permissions(self) -> list[Permission]:
        res = await self.session.execute(select(Permission).order_by(Permission.module, Permission.code))
        return list(res.scalars().all())

    async def get_permissions_by_codes(self, codes: list[str]) -> list[Permission]:
        res = await self.session.execute(select(Permission).where(Permission.code.in_(codes)))
        return list(res.scalars().all())

    async def list_workspace_roles(self, workspace_id: uuid.UUID) -> list[Role]:
        res = await self.session.execute(
            select(Role)
            .where(or_(Role.workspace_id.is_(None), Role.workspace_id == workspace_id))
            .order_by(Role.is_system.desc(), Role.name.asc())
        )
        return list(res.scalars().all())

    async def get_system_role_by_slug(self, slug: str) -> Role | None:
        res = await self.session.execute(
            select(Role).where(Role.workspace_id.is_(None), Role.is_system.is_(True), Role.slug == slug)
        )
        return res.scalar_one_or_none()

    async def get_role_for_workspace(
        self, workspace_id: uuid.UUID, role_id: uuid.UUID
    ) -> Role | None:
        res = await self.session.execute(
            select(Role).where(
                Role.id == role_id,
                or_(Role.workspace_id.is_(None), Role.workspace_id == workspace_id),
            )
        )
        return res.scalar_one_or_none()

    async def get_workspace_role_by_slug(
        self, workspace_id: uuid.UUID, slug: str
    ) -> Role | None:
        res = await self.session.execute(
            select(Role).where(
                Role.slug == slug,
                or_(Role.workspace_id.is_(None), Role.workspace_id == workspace_id),
            )
        )
        return res.scalar_one_or_none()

    async def create_custom_role(
        self,
        *,
        workspace_id: uuid.UUID,
        name: str,
        slug: str,
        description: str,
        permissions: list[Permission],
    ) -> Role:
        role = Role(
            workspace_id=workspace_id,
            name=name.strip(),
            slug=slug,
            is_system=False,
            description=description.strip(),
        )
        self.session.add(role)
        await self.session.flush()
        for perm in permissions:
            self.session.add(RolePermission(role_id=role.id, permission_id=perm.id))
        await self.session.flush()
        return role

    async def resolve_effective_role(
        self,
        *,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID,
        project_id: uuid.UUID | None = None,
    ) -> tuple[WorkspaceMember | None, Role | None]:
        ws_member = (
            await self.session.execute(
                select(WorkspaceMember).where(
                    WorkspaceMember.workspace_id == workspace_id,
                    WorkspaceMember.user_id == user_id,
                    WorkspaceMember.status == "active",
                )
            )
        ).scalar_one_or_none()
        if ws_member is None:
            return None, None

        effective_role_id = ws_member.role_id
        if project_id is not None:
            project_exists = (
                await self.session.execute(
                    select(Project.id).where(
                        Project.id == project_id,
                        Project.workspace_id == workspace_id,
                    )
                )
            ).scalar_one_or_none()
            if project_exists is None:
                return ws_member, None

            proj_member = (
                await self.session.execute(
                    select(ProjectMember).where(
                        ProjectMember.workspace_id == workspace_id,
                        ProjectMember.project_id == project_id,
                        ProjectMember.user_id == user_id,
                    )
                )
            ).scalar_one_or_none()
            if proj_member is not None:
                effective_role_id = proj_member.role_id

        role = (
            await self.session.execute(select(Role).where(Role.id == effective_role_id))
        ).scalar_one_or_none()
        return ws_member, role
