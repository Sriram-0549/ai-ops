import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.modules.rbac.dependencies import WorkspaceContext, require_permission
from app.modules.projects.schemas import (
    ProjectCreateRequest,
    ProjectOut,
    ProjectUpdateRequest,
)
from app.modules.projects.service import ProjectService

router = APIRouter(prefix="/workspaces/{workspace_id}/projects", tags=["Projects"])


@router.get("", response_model=list[ProjectOut])
async def list_projects(
    workspace_id: uuid.UUID,
    include_inactive: bool = Query(default=False),
    _ctx: WorkspaceContext = Depends(require_permission("projects.read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[ProjectOut]:
    """List projects belonging to this workspace."""
    return await ProjectService(session, workspace_id).list_projects(
        include_inactive=include_inactive
    )


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    workspace_id: uuid.UUID,
    payload: ProjectCreateRequest,
    ctx: WorkspaceContext = Depends(require_permission("projects.write")),
    session: AsyncSession = Depends(get_db_session),
) -> ProjectOut:
    """Create a new project inside this workspace."""
    return await ProjectService(session, workspace_id).create_project(ctx.user.id, payload)


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("projects.read")),
    session: AsyncSession = Depends(get_db_session),
) -> ProjectOut:
    """Get a single project by ID within this workspace."""
    return await ProjectService(session, workspace_id).get_project(project_id)


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: ProjectUpdateRequest,
    _ctx: WorkspaceContext = Depends(require_permission("projects.write")),
    session: AsyncSession = Depends(get_db_session),
) -> ProjectOut:
    """Update project metadata or project-specific settings."""
    return await ProjectService(session, workspace_id).update_project(project_id, payload)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("projects.delete")),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Delete a project from this workspace."""
    await ProjectService(session, workspace_id).delete_project(project_id)
