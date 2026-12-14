import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.modules.rbac.dependencies import WorkspaceContext, require_permission
from app.modules.rbac.schemas import (
    AssignMemberRoleRequest,
    CreateRoleRequest,
    PermissionOut,
    RoleOut,
)
from app.modules.rbac.service import RbacService

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["RBAC"])


@router.get("/permissions", response_model=list[PermissionOut])
async def list_permissions(
    _ctx: WorkspaceContext = Depends(require_permission("rbac.read")),
    session: AsyncSession = Depends(get_db_session),
):
    """List the canonical platform permission catalog."""
    return await RbacService(session).list_permissions()


@router.get("/roles", response_model=list[RoleOut])
async def list_roles(
    workspace_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("rbac.read")),
    session: AsyncSession = Depends(get_db_session),
):
    """List system and custom roles available in this workspace."""
    return await RbacService(session).list_roles(workspace_id)


@router.post("/roles", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
async def create_custom_role(
    workspace_id: uuid.UUID,
    payload: CreateRoleRequest,
    ctx: WorkspaceContext = Depends(require_permission("rbac.manage")),
    session: AsyncSession = Depends(get_db_session),
):
    """Create a workspace-scoped custom RBAC role."""
    return await RbacService(session).create_custom_role(
        workspace_id, payload, actor_permissions=set(ctx.permissions)
    )


@router.patch("/members/{member_id}/role")
async def update_member_role(
    workspace_id: uuid.UUID,
    member_id: uuid.UUID,
    payload: AssignMemberRoleRequest,
    ctx: WorkspaceContext = Depends(require_permission("members.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """Update a workspace member's assigned role."""
    member = await RbacService(session).assign_workspace_member_role(
        workspace_id=workspace_id,
        member_id=member_id,
        role_id=payload.role_id,
        actor_user_id=ctx.user.id,
        actor_permissions=set(ctx.permissions),
    )
    return {
        "id": str(member.id),
        "workspace_id": str(member.workspace_id),
        "user_id": str(member.user_id),
        "role_id": str(member.role_id),
        "status": member.status,
    }


@router.put("/projects/{project_id}/members/{user_id}/role")
async def set_project_member_role(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: AssignMemberRoleRequest,
    ctx: WorkspaceContext = Depends(require_permission("members.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    """Set a project-level role override for a workspace member."""
    return await RbacService(session).set_project_member_role(
        workspace_id=workspace_id,
        project_id=project_id,
        user_id=user_id,
        role_id=payload.role_id,
        actor_permissions=set(ctx.permissions),
    )
