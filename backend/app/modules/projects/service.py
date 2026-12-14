import uuid

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.modules.projects.models import Project
from app.modules.projects.repository import ProjectTenantRepository
from app.modules.projects.schemas import (
    ProjectCreateRequest,
    ProjectOut,
    ProjectUpdateRequest,
)


class ProjectService:
    """Business logic for workspace-scoped project management."""

    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.repo = ProjectTenantRepository(session, workspace_id)

    async def list_projects(self, include_inactive: bool = False) -> list[ProjectOut]:
        projects = await self.repo.list_projects(include_inactive=include_inactive)
        return [ProjectOut.from_orm_project(p) for p in projects]

    async def create_project(
        self, actor_user_id: uuid.UUID, payload: ProjectCreateRequest
    ) -> ProjectOut:
        slug = payload.resolved_slug()
        if await self.repo.get_by_slug(slug) is not None:
            raise AppException(
                code="PROJECT_SLUG_EXISTS",
                message=f"Project with slug '{slug}' already exists in this workspace.",
                status_code=status.HTTP_409_CONFLICT,
            )

        project = Project(
            workspace_id=self.workspace_id,
            name=payload.name.strip(),
            slug=slug,
            environment=payload.environment,
            runtime_type=payload.runtime_type,
            primary_namespace=payload.primary_namespace,
            description=payload.description.strip() if payload.description else None,
            settings_json=payload.settings.model_dump(),
            created_by=actor_user_id,
            is_active=True,
        )
        self.session.add(project)
        await self.session.commit()
        await self.session.refresh(project)
        return ProjectOut.from_orm_project(project)

    async def get_project(self, project_id: uuid.UUID) -> ProjectOut:
        project = await self.repo.get_by_id(project_id)
        if project is None:
            raise AppException(
                code="PROJECT_NOT_FOUND",
                message="Project not found in this workspace.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return ProjectOut.from_orm_project(project)

    async def update_project(
        self, project_id: uuid.UUID, payload: ProjectUpdateRequest
    ) -> ProjectOut:
        project = await self.repo.get_by_id(project_id)
        if project is None:
            raise AppException(
                code="PROJECT_NOT_FOUND",
                message="Project not found in this workspace.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if payload.name is not None:
            project.name = payload.name.strip()
        if payload.environment is not None:
            project.environment = payload.environment
        if payload.runtime_type is not None:
            project.runtime_type = payload.runtime_type
        if "primary_namespace" in payload.model_fields_set:
            project.primary_namespace = payload.primary_namespace
        if "description" in payload.model_fields_set:
            project.description = payload.description.strip() if payload.description else None
        if payload.is_active is not None:
            project.is_active = payload.is_active
        if payload.settings is not None:
            project.settings_json = payload.settings.model_dump()

        await self.session.commit()
        await self.session.refresh(project)
        return ProjectOut.from_orm_project(project)

    async def delete_project(self, project_id: uuid.UUID) -> None:
        project = await self.repo.get_by_id(project_id)
        if project is None:
            raise AppException(
                code="PROJECT_NOT_FOUND",
                message="Project not found in this workspace.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        await self.session.delete(project)
        await self.session.commit()
