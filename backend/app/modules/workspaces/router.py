import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.modules.auth.dependencies import get_current_active_user
from app.modules.rbac.dependencies import WorkspaceContext, require_permission
from app.modules.users.models import User
from app.modules.workspaces.schemas import (
    AcceptInvitationRequest,
    AddMemberRequest,
    CreateInvitationRequest,
    DashboardSummaryOut,
    InvitationOut,
    WorkspaceCreateRequest,
    WorkspaceMemberOut,
    WorkspaceOut,
    WorkspaceUpdateRequest,
)
from app.modules.workspaces.service import WorkspaceService

router = APIRouter(prefix="/workspaces", tags=["Workspaces"])


@router.get("", response_model=list[WorkspaceOut])
async def list_workspaces(
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[WorkspaceOut]:
    """List workspaces the authenticated user belongs to."""
    return await WorkspaceService(session).list_user_workspaces(current_user.id)


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
async def create_workspace(
    payload: WorkspaceCreateRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceOut:
    """Create a new workspace and assign the creator as owner."""
    return await WorkspaceService(session).create_workspace(current_user, payload)


@router.get("/invitations/pending", response_model=list[InvitationOut])
async def list_my_invitations(
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[InvitationOut]:
    """List pending workspace invitations for the current user's email."""
    return await WorkspaceService(session).list_my_pending_invitations(current_user)


@router.post("/invitations/accept", response_model=WorkspaceOut)
async def accept_invitation(
    payload: AcceptInvitationRequest,
    current_user: User = Depends(get_current_active_user),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceOut:
    """Accept a workspace invitation using its token."""
    return await WorkspaceService(session).accept_invitation(current_user, payload.token)


@router.get("/{workspace_id}", response_model=WorkspaceOut)
async def get_workspace(
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission("dashboard.read")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceOut:
    """Get workspace details."""
    return await WorkspaceService(session).get_workspace(
        workspace_id, ctx.role_slug, ctx.permissions
    )


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
async def update_workspace(
    workspace_id: uuid.UUID,
    payload: WorkspaceUpdateRequest,
    ctx: WorkspaceContext = Depends(require_permission("workspaces.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceOut:
    """Update workspace name or description."""
    return await WorkspaceService(session).update_workspace(
        workspace_id, payload, ctx.role_slug, ctx.permissions
    )


@router.get("/{workspace_id}/dashboard/summary", response_model=DashboardSummaryOut)
async def get_dashboard_summary(
    workspace_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission("dashboard.read")),
    session: AsyncSession = Depends(get_db_session),
) -> DashboardSummaryOut:
    """Return aggregated workspace summary counts."""
    return await WorkspaceService(session).get_dashboard_summary(workspace_id, ctx.role_slug)


@router.get("/{workspace_id}/members", response_model=list[WorkspaceMemberOut])
async def list_members(
    workspace_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("members.read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[WorkspaceMemberOut]:
    """List all members of the workspace."""
    return await WorkspaceService(session).list_members(workspace_id)


@router.post(
    "/{workspace_id}/members",
    response_model=WorkspaceMemberOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_member(
    workspace_id: uuid.UUID,
    payload: AddMemberRequest,
    _ctx: WorkspaceContext = Depends(require_permission("members.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> WorkspaceMemberOut:
    """Directly add an existing registered user to the workspace."""
    return await WorkspaceService(session).add_member(workspace_id, payload)


@router.delete("/{workspace_id}/members/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    workspace_id: uuid.UUID,
    member_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_permission("members.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Remove a member from the workspace."""
    await WorkspaceService(session).remove_member(workspace_id, member_id, ctx.user.id)


@router.get("/{workspace_id}/invitations", response_model=list[InvitationOut])
async def list_invitations(
    workspace_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("members.read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[InvitationOut]:
    """List workspace invitations."""
    return await WorkspaceService(session).list_workspace_invitations(workspace_id)


@router.post(
    "/{workspace_id}/invitations",
    response_model=InvitationOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_invitation(
    workspace_id: uuid.UUID,
    payload: CreateInvitationRequest,
    ctx: WorkspaceContext = Depends(require_permission("members.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> InvitationOut:
    """Create an email-based workspace invitation."""
    return await WorkspaceService(session).create_invitation(workspace_id, ctx.user.id, payload)
