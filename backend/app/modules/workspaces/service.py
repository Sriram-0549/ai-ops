import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.core.security import hash_token
from app.modules.rbac.catalog import ensure_system_rbac_seeded
from app.modules.rbac.repository import RbacRepository
from app.modules.users.models import User
from app.modules.users.repository import UserRepository
from app.modules.workspaces.models import Workspace, WorkspaceInvitation, WorkspaceMember
from app.modules.workspaces.repository import (
    WorkspaceMemberTenantRepository,
    WorkspaceRepository,
)
from app.modules.workspaces.schemas import (
    AddMemberRequest,
    CreateInvitationRequest,
    DashboardSummaryOut,
    InvitationOut,
    WorkspaceCreateRequest,
    WorkspaceMemberOut,
    WorkspaceOut,
    WorkspaceUpdateRequest,
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class WorkspaceService:
    """Business logic for workspace lifecycle, membership, and invitations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = WorkspaceRepository(session)
        self.rbac = RbacRepository(session)
        self.users = UserRepository(session)

    async def list_user_workspaces(self, user_id: uuid.UUID) -> list[WorkspaceOut]:
        rows = await self.repo.list_for_user(user_id)
        return [
            WorkspaceOut(
                id=ws.id,
                name=ws.name,
                slug=ws.slug,
                description=ws.description,
                owner_id=ws.owner_id,
                status=ws.status,
                role_slug=role.slug,
                permissions=sorted(p.code for p in role.permissions),
                created_at=ws.created_at,
                updated_at=ws.updated_at,
            )
            for ws, role in rows
        ]

    async def create_workspace(
        self, owner: User, payload: WorkspaceCreateRequest
    ) -> WorkspaceOut:
        slug = payload.resolved_slug()
        if await self.repo.get_by_slug(slug) is not None:
            raise AppException(
                code="WORKSPACE_SLUG_EXISTS",
                message=f"A workspace with slug '{slug}' already exists.",
                status_code=status.HTTP_409_CONFLICT,
            )

        owner_role = await self.rbac.get_system_role_by_slug("owner")
        if owner_role is None:
            await ensure_system_rbac_seeded(self.session)
            owner_role = await self.rbac.get_system_role_by_slug("owner")
            if owner_role is None:
                raise AppException(
                    code="RBAC_NOT_INITIALIZED",
                    message="System RBAC roles are not initialized.",
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )

        ws = Workspace(
            name=payload.name.strip(),
            slug=slug,
            description=payload.description.strip() if payload.description else None,
            owner_id=owner.id,
            status="active",
        )
        self.session.add(ws)
        await self.session.flush()

        member = WorkspaceMember(
            workspace_id=ws.id,
            user_id=owner.id,
            role_id=owner_role.id,
            status="active",
        )
        self.session.add(member)
        await self.session.commit()
        await self.session.refresh(ws)

        return WorkspaceOut(
            id=ws.id,
            name=ws.name,
            slug=ws.slug,
            description=ws.description,
            owner_id=ws.owner_id,
            status=ws.status,
            role_slug=owner_role.slug,
            permissions=sorted(p.code for p in owner_role.permissions),
            created_at=ws.created_at,
            updated_at=ws.updated_at,
        )

    async def get_workspace(
        self, workspace_id: uuid.UUID, role_slug: str, permissions: frozenset[str]
    ) -> WorkspaceOut:
        ws = await self.repo.get_by_id(workspace_id)
        if ws is None:
            raise AppException(
                code="WORKSPACE_NOT_FOUND",
                message="Workspace not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return WorkspaceOut(
            id=ws.id,
            name=ws.name,
            slug=ws.slug,
            description=ws.description,
            owner_id=ws.owner_id,
            status=ws.status,
            role_slug=role_slug,
            permissions=sorted(permissions),
            created_at=ws.created_at,
            updated_at=ws.updated_at,
        )

    async def update_workspace(
        self,
        workspace_id: uuid.UUID,
        payload: WorkspaceUpdateRequest,
        role_slug: str,
        permissions: frozenset[str],
    ) -> WorkspaceOut:
        ws = await self.repo.get_by_id(workspace_id)
        if ws is None:
            raise AppException(
                code="WORKSPACE_NOT_FOUND",
                message="Workspace not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if payload.name is not None:
            ws.name = payload.name.strip()
        if payload.description is not None:
            ws.description = payload.description.strip() or None
        await self.session.commit()
        await self.session.refresh(ws)
        return WorkspaceOut(
            id=ws.id,
            name=ws.name,
            slug=ws.slug,
            description=ws.description,
            owner_id=ws.owner_id,
            status=ws.status,
            role_slug=role_slug,
            permissions=sorted(permissions),
            created_at=ws.created_at,
            updated_at=ws.updated_at,
        )

    async def list_members(self, workspace_id: uuid.UUID) -> list[WorkspaceMemberOut]:
        tenant_repo = WorkspaceMemberTenantRepository(self.session, workspace_id)
        rows = await tenant_repo.list_members_with_details()
        return [
            WorkspaceMemberOut(
                id=member.id,
                workspace_id=member.workspace_id,
                user_id=user.id,
                email=user.email,
                full_name=user.full_name,
                role_id=role.id,
                role_slug=role.slug,
                role_name=role.name,
                status=member.status,
                joined_at=member.joined_at,
            )
            for member, user, role in rows
        ]

    async def add_member(
        self, workspace_id: uuid.UUID, payload: AddMemberRequest
    ) -> WorkspaceMemberOut:
        target_user = await self.users.get_by_email(payload.email)
        if target_user is None or not target_user.is_active:
            raise AppException(
                code="USER_NOT_FOUND",
                message="No active user found with that email address.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        role = await self.rbac.get_workspace_role_by_slug(workspace_id, payload.role_slug)
        if role is None:
            raise AppException(
                code="ROLE_NOT_FOUND",
                message=f"Role '{payload.role_slug}' not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        tenant_repo = WorkspaceMemberTenantRepository(self.session, workspace_id)
        existing = await tenant_repo.get_member_by_user(target_user.id)
        if existing is not None:
            raise AppException(
                code="MEMBER_ALREADY_EXISTS",
                message="User is already a member of this workspace.",
                status_code=status.HTTP_409_CONFLICT,
            )

        member = WorkspaceMember(
            workspace_id=workspace_id,
            user_id=target_user.id,
            role_id=role.id,
            status="active",
        )
        self.session.add(member)
        await self.session.commit()
        await self.session.refresh(member)

        return WorkspaceMemberOut(
            id=member.id,
            workspace_id=member.workspace_id,
            user_id=target_user.id,
            email=target_user.email,
            full_name=target_user.full_name,
            role_id=role.id,
            role_slug=role.slug,
            role_name=role.name,
            status=member.status,
            joined_at=member.joined_at,
        )

    async def remove_member(
        self, workspace_id: uuid.UUID, member_id: uuid.UUID, actor_user_id: uuid.UUID
    ) -> None:
        tenant_repo = WorkspaceMemberTenantRepository(self.session, workspace_id)
        member = await tenant_repo.get_member_by_id(member_id)
        if member is None:
            raise AppException(
                code="MEMBER_NOT_FOUND",
                message="Workspace member not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if member.user_id == actor_user_id:
            raise AppException(
                code="SELF_REMOVAL_FORBIDDEN",
                message="You cannot remove yourself from the workspace.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        ws = await self.repo.get_by_id(workspace_id)
        if ws and ws.owner_id == member.user_id:
            raise AppException(
                code="OWNER_PROTECTED",
                message="Cannot remove the workspace owner.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        await self.session.delete(member)
        await self.session.commit()

    async def create_invitation(
        self,
        workspace_id: uuid.UUID,
        invited_by: uuid.UUID,
        payload: CreateInvitationRequest,
    ) -> InvitationOut:
        role = await self.rbac.get_workspace_role_by_slug(workspace_id, payload.role_slug)
        if role is None:
            raise AppException(
                code="ROLE_NOT_FOUND",
                message=f"Role '{payload.role_slug}' not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        email_lower = payload.email.strip().lower()
        existing_user = await self.users.get_by_email(email_lower)
        if existing_user is not None:
            tenant_repo = WorkspaceMemberTenantRepository(self.session, workspace_id)
            if await tenant_repo.get_member_by_user(existing_user.id) is not None:
                raise AppException(
                    code="MEMBER_ALREADY_EXISTS",
                    message="User is already a member of this workspace.",
                    status_code=status.HTTP_409_CONFLICT,
                )

        raw_token = f"nx_inv_{secrets.token_urlsafe(32)}"
        invitation = WorkspaceInvitation(
            workspace_id=workspace_id,
            email=email_lower,
            role_id=role.id,
            invited_by=invited_by,
            token_hash=hash_token(raw_token),
            status="pending",
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
        self.session.add(invitation)
        await self.session.commit()
        await self.session.refresh(invitation)

        ws = await self.repo.get_by_id(workspace_id)
        return InvitationOut(
            id=invitation.id,
            workspace_id=invitation.workspace_id,
            workspace_name=ws.name if ws else None,
            email=invitation.email,
            role_id=role.id,
            role_slug=role.slug,
            status=invitation.status,
            expires_at=invitation.expires_at,
            created_at=invitation.created_at,
            invite_token=raw_token,
        )

    async def list_workspace_invitations(self, workspace_id: uuid.UUID) -> list[InvitationOut]:
        tenant_repo = WorkspaceMemberTenantRepository(self.session, workspace_id)
        rows = await tenant_repo.list_invitations()
        return [
            InvitationOut(
                id=inv.id,
                workspace_id=inv.workspace_id,
                email=inv.email,
                role_id=role.id,
                role_slug=role.slug,
                status=inv.status,
                expires_at=inv.expires_at,
                created_at=inv.created_at,
            )
            for inv, role in rows
        ]

    async def list_my_pending_invitations(self, user: User) -> list[InvitationOut]:
        rows = await self.repo.list_pending_invitations_for_email(user.email)
        return [
            InvitationOut(
                id=inv.id,
                workspace_id=inv.workspace_id,
                workspace_name=ws.name,
                email=inv.email,
                role_id=role.id,
                role_slug=role.slug,
                status=inv.status,
                expires_at=inv.expires_at,
                created_at=inv.created_at,
            )
            for inv, ws, role in rows
        ]

    async def accept_invitation(self, user: User, raw_token: str) -> WorkspaceOut:
        invitation = await self.repo.get_invitation_by_hash(hash_token(raw_token))
        if invitation is None or invitation.status != "pending":
            raise AppException(
                code="INVALID_INVITATION",
                message="Invitation token is invalid or no longer pending.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if _ensure_utc(invitation.expires_at) <= datetime.now(timezone.utc):
            invitation.status = "expired"
            await self.session.commit()
            raise AppException(
                code="INVITATION_EXPIRED",
                message="This workspace invitation has expired.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if invitation.email.lower() != user.email.lower():
            raise AppException(
                code="INVITATION_EMAIL_MISMATCH",
                message="This invitation was issued for a different email address.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        tenant_repo = WorkspaceMemberTenantRepository(self.session, invitation.workspace_id)
        existing = await tenant_repo.get_member_by_user(user.id)
        if existing is None:
            member = WorkspaceMember(
                workspace_id=invitation.workspace_id,
                user_id=user.id,
                role_id=invitation.role_id,
                status="active",
            )
            self.session.add(member)

        invitation.status = "accepted"
        invitation.accepted_at = datetime.now(timezone.utc)
        await self.session.commit()

        role = await self.rbac.get_role_for_workspace(invitation.workspace_id, invitation.role_id)
        perms = frozenset(p.code for p in role.permissions) if role else frozenset()
        return await self.get_workspace(
            invitation.workspace_id,
            role.slug if role else "viewer",
            perms,
        )

    async def get_dashboard_summary(
        self, workspace_id: uuid.UUID, role_slug: str
    ) -> DashboardSummaryOut:
        ws = await self.repo.get_by_id(workspace_id)
        if ws is None:
            raise AppException(
                code="WORKSPACE_NOT_FOUND",
                message="Workspace not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        counts = await WorkspaceMemberTenantRepository(self.session, workspace_id).get_summary_counts()
        return DashboardSummaryOut(
            workspace_id=ws.id,
            workspace_name=ws.name,
            role_slug=role_slug,
            **counts,
        )
