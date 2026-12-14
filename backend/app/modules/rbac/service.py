import uuid

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.modules.projects.models import Project, ProjectMember
from app.modules.rbac.models import Permission, Role
from app.modules.rbac.repository import RbacRepository
from app.modules.rbac.schemas import CreateRoleRequest
from app.modules.workspaces.models import WorkspaceMember


class RbacService:
    """Business logic for workspace RBAC roles and member role assignments."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = RbacRepository(session)

    async def list_permissions(self) -> list[Permission]:
        return await self.repo.list_permissions()

    async def list_roles(self, workspace_id: uuid.UUID) -> list[Role]:
        return await self.repo.list_workspace_roles(workspace_id)

    async def create_custom_role(
        self,
        workspace_id: uuid.UUID,
        payload: CreateRoleRequest,
        *,
        actor_permissions: set[str] | None = None,
    ) -> Role:
        existing = await self.repo.get_workspace_role_by_slug(workspace_id, payload.slug)
        if existing is not None:
            raise AppException(
                code="ROLE_ALREADY_EXISTS",
                message=f"Role with slug '{payload.slug}' already exists.",
                status_code=status.HTTP_409_CONFLICT,
            )

        perms = await self.repo.get_permissions_by_codes(payload.permission_codes)
        found_codes = {p.code for p in perms}
        unknown = sorted(set(payload.permission_codes) - found_codes)
        if unknown:
            raise AppException(
                code="INVALID_PERMISSION_CODES",
                message=f"Unknown permission codes: {', '.join(unknown)}",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if actor_permissions is not None:
            escalated = sorted(found_codes - actor_permissions)
            if escalated:
                raise AppException(
                    code="PRIVILEGE_ESCALATION_FORBIDDEN",
                    message=(
                        "Cannot create a custom role with permissions you do not hold: "
                        f"{', '.join(escalated)}"
                    ),
                    status_code=status.HTTP_403_FORBIDDEN,
                )

        role = await self.repo.create_custom_role(
            workspace_id=workspace_id,
            name=payload.name,
            slug=payload.slug,
            description=payload.description,
            permissions=perms,
        )
        await self.session.commit()
        await self.session.refresh(role)
        return role

    async def assign_workspace_member_role(
        self,
        *,
        workspace_id: uuid.UUID,
        member_id: uuid.UUID,
        role_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        actor_permissions: set[str] | None = None,
    ) -> WorkspaceMember:
        member = (
            await self.session.execute(
                select(WorkspaceMember).where(
                    WorkspaceMember.id == member_id,
                    WorkspaceMember.workspace_id == workspace_id,
                )
            )
        ).scalar_one_or_none()
        if member is None:
            raise AppException(
                code="MEMBER_NOT_FOUND",
                message="Workspace member not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        role = await self.repo.get_role_for_workspace(workspace_id, role_id)
        if role is None:
            raise AppException(
                code="ROLE_NOT_FOUND",
                message="Role not found in this workspace.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if actor_permissions is not None:
            target_perms = {p.code for p in role.permissions}
            escalated = sorted(target_perms - actor_permissions)
            if escalated:
                raise AppException(
                    code="PRIVILEGE_ESCALATION_FORBIDDEN",
                    message=(
                        "Cannot assign a role containing permissions you do not hold: "
                        f"{', '.join(escalated)}"
                    ),
                    status_code=status.HTTP_403_FORBIDDEN,
                )

        current_role = (
            await self.session.execute(select(Role).where(Role.id == member.role_id))
        ).scalar_one_or_none()
        if current_role and current_role.slug == "owner" and role.slug != "owner":
            owners_count = len(
                (
                    await self.session.execute(
                        select(WorkspaceMember).where(
                            WorkspaceMember.workspace_id == workspace_id,
                            WorkspaceMember.role_id == current_role.id,
                            WorkspaceMember.status == "active",
                        )
                    )
                )
                .scalars()
                .all()
            )
            if owners_count <= 1:
                raise AppException(
                    code="LAST_OWNER_PROTECTED",
                    message="Cannot demote the last active owner of the workspace.",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )

        if member.user_id == actor_user_id and current_role and current_role.slug == "owner" and role.slug != "owner":
            raise AppException(
                code="SELF_DEMOTION_FORBIDDEN",
                message="Owners cannot demote themselves directly.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        member.role_id = role.id
        await self.session.commit()
        await self.session.refresh(member)
        return member

    async def set_project_member_role(
        self,
        *,
        workspace_id: uuid.UUID,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        role_id: uuid.UUID,
        actor_permissions: set[str] | None = None,
    ) -> dict:
        project = (
            await self.session.execute(
                select(Project).where(
                    Project.id == project_id,
                    Project.workspace_id == workspace_id,
                )
            )
        ).scalar_one_or_none()
        if project is None:
            raise AppException(
                code="PROJECT_NOT_FOUND",
                message="Project not found in this workspace.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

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
            raise AppException(
                code="MEMBER_NOT_FOUND",
                message="User must be an active workspace member before receiving a project role override.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        role = await self.repo.get_role_for_workspace(workspace_id, role_id)
        if role is None:
            raise AppException(
                code="ROLE_NOT_FOUND",
                message="Role not found in this workspace.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if actor_permissions is not None:
            target_perms = {p.code for p in role.permissions}
            escalated = sorted(target_perms - actor_permissions)
            if escalated:
                raise AppException(
                    code="PRIVILEGE_ESCALATION_FORBIDDEN",
                    message=(
                        "Cannot assign a project role containing permissions you do not hold: "
                        f"{', '.join(escalated)}"
                    ),
                    status_code=status.HTTP_403_FORBIDDEN,
                )

        proj_member = (
            await self.session.execute(
                select(ProjectMember).where(
                    ProjectMember.workspace_id == workspace_id,
                    ProjectMember.project_id == project_id,
                    ProjectMember.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if proj_member is None:
            proj_member = ProjectMember(
                workspace_id=workspace_id,
                project_id=project_id,
                user_id=user_id,
                role_id=role.id,
            )
            self.session.add(proj_member)
        else:
            proj_member.role_id = role.id

        await self.session.commit()
        return {
            "workspace_id": workspace_id,
            "project_id": project_id,
            "user_id": user_id,
            "role_id": role.id,
            "role_slug": role.slug,
        }
