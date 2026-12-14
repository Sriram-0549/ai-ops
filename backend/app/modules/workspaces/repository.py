import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.db.repository import TenantRepository
from app.modules.approvals.models import ApprovalRequest
from app.modules.connectors.models import Connector
from app.modules.incidents.models import Incident
from app.modules.projects.models import Project
from app.modules.rbac.models import Role
from app.modules.users.models import User
from app.modules.workspaces.models import Workspace, WorkspaceInvitation, WorkspaceMember


class WorkspaceRepository:
    """Data access for workspaces and cross-workspace membership lookups."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, workspace_id: uuid.UUID) -> Workspace | None:
        res = await self.session.execute(select(Workspace).where(Workspace.id == workspace_id))
        return res.scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> Workspace | None:
        res = await self.session.execute(select(Workspace).where(Workspace.slug == slug))
        return res.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[tuple[Workspace, Role]]:
        res = await self.session.execute(
            select(Workspace, Role)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .join(Role, Role.id == WorkspaceMember.role_id)
            .where(
                WorkspaceMember.user_id == user_id,
                WorkspaceMember.status == "active",
                Workspace.status == "active",
            )
            .order_by(Workspace.created_at.asc())
        )
        return list(res.all())

    async def list_pending_invitations_for_email(
        self, email: str
    ) -> list[tuple[WorkspaceInvitation, Workspace, Role]]:
        res = await self.session.execute(
            select(WorkspaceInvitation, Workspace, Role)
            .join(Workspace, Workspace.id == WorkspaceInvitation.workspace_id)
            .join(Role, Role.id == WorkspaceInvitation.role_id)
            .where(
                WorkspaceInvitation.email == email.lower(),
                WorkspaceInvitation.status == "pending",
            )
            .order_by(WorkspaceInvitation.created_at.desc())
        )
        return list(res.all())

    async def get_invitation_by_hash(self, token_hash: str) -> WorkspaceInvitation | None:
        res = await self.session.execute(
            select(WorkspaceInvitation).where(WorkspaceInvitation.token_hash == token_hash)
        )
        return res.scalar_one_or_none()


class WorkspaceMemberTenantRepository(TenantRepository[WorkspaceMember]):
    model = WorkspaceMember

    async def list_members_with_details(self) -> list[tuple[WorkspaceMember, User, Role]]:
        res = await self.session.execute(
            select(WorkspaceMember, User, Role)
            .join(User, User.id == WorkspaceMember.user_id)
            .join(Role, Role.id == WorkspaceMember.role_id)
            .where(WorkspaceMember.workspace_id == self.workspace_id)
            .order_by(WorkspaceMember.joined_at.asc())
        )
        return list(res.all())

    async def get_member_by_user(self, user_id: uuid.UUID) -> WorkspaceMember | None:
        res = await self.session.execute(
            self.scoped_select().where(WorkspaceMember.user_id == user_id)
        )
        return res.scalar_one_or_none()

    async def get_member_by_id(self, member_id: uuid.UUID) -> WorkspaceMember | None:
        res = await self.session.execute(
            self.scoped_select().where(WorkspaceMember.id == member_id)
        )
        return res.scalar_one_or_none()

    async def list_invitations(self) -> list[tuple[WorkspaceInvitation, Role]]:
        res = await self.session.execute(
            select(WorkspaceInvitation, Role)
            .join(Role, Role.id == WorkspaceInvitation.role_id)
            .where(WorkspaceInvitation.workspace_id == self.workspace_id)
            .order_by(WorkspaceInvitation.created_at.desc())
        )
        return list(res.all())

    async def get_summary_counts(self) -> dict[str, int]:
        total_projects = (
            await self.session.execute(
                select(func.count(Project.id)).where(Project.workspace_id == self.workspace_id)
            )
        ).scalar_one()
        active_projects = (
            await self.session.execute(
                select(func.count(Project.id)).where(
                    Project.workspace_id == self.workspace_id,
                    Project.is_active.is_(True),
                )
            )
        ).scalar_one()
        member_count = (
            await self.session.execute(
                select(func.count(WorkspaceMember.id)).where(
                    WorkspaceMember.workspace_id == self.workspace_id,
                    WorkspaceMember.status == "active",
                )
            )
        ).scalar_one()
        pending_invitations = (
            await self.session.execute(
                select(func.count(WorkspaceInvitation.id)).where(
                    WorkspaceInvitation.workspace_id == self.workspace_id,
                    WorkspaceInvitation.status == "pending",
                )
            )
        ).scalar_one()
        connectors_online = (
            await self.session.execute(
                select(func.count(Connector.id)).where(
                    Connector.workspace_id == self.workspace_id,
                    Connector.is_active.is_(True),
                    Connector.status == "connected",
                )
            )
        ).scalar_one()
        active_incidents = (
            await self.session.execute(
                select(func.count(Incident.id)).where(
                    Incident.workspace_id == self.workspace_id,
                    Incident.status.in_(["open", "acknowledged", "investigating"]),
                )
            )
        ).scalar_one()
        pending_approvals = (
            await self.session.execute(
                select(func.count(ApprovalRequest.id)).where(
                    ApprovalRequest.workspace_id == self.workspace_id,
                    ApprovalRequest.status == "pending",
                    ApprovalRequest.expires_at > utcnow(),
                )
            )
        ).scalar_one()
        return {
            "total_projects": int(total_projects or 0),
            "active_projects": int(active_projects or 0),
            "member_count": int(member_count or 0),
            "pending_invitations": int(pending_invitations or 0),
            "connectors_online": int(connectors_online or 0),
            "active_incidents": int(active_incidents or 0),
            "pending_approvals": int(pending_approvals or 0),
        }
