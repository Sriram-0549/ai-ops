import uuid
from dataclasses import dataclass

from fastapi import Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.db.session import get_db_session
from app.modules.auth.dependencies import get_current_active_user
from app.modules.rbac.repository import RbacRepository
from app.modules.users.models import User


@dataclass(frozen=True)
class WorkspaceContext:
    user: User
    workspace_id: uuid.UUID
    project_id: uuid.UUID | None
    role_slug: str
    permissions: frozenset[str]


def _parse_uuid_param(request: Request, name: str) -> uuid.UUID:
    raw = request.path_params.get(name)
    if not raw:
        raise AppException(
            code="INVALID_SCOPE",
            message=f"Missing required path parameter '{name}'.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    try:
        return uuid.UUID(str(raw))
    except ValueError as exc:
        raise AppException(
            code="INVALID_IDENTIFIER",
            message=f"Invalid UUID for '{name}'.",
            status_code=status.HTTP_400_BAD_REQUEST,
        ) from exc


def require_permission(permission_code: str):
    """Enforce workspace membership, optional project scoping, and RBAC permission."""

    async def _dependency(
        request: Request,
        current_user: User = Depends(get_current_active_user),
        session: AsyncSession = Depends(get_db_session),
    ) -> WorkspaceContext:
        workspace_id = _parse_uuid_param(request, "workspace_id")
        project_id: uuid.UUID | None = None
        if "project_id" in request.path_params:
            project_id = _parse_uuid_param(request, "project_id")

        repo = RbacRepository(session)
        ws_member, role = await repo.resolve_effective_role(
            workspace_id=workspace_id,
            user_id=current_user.id,
            project_id=project_id,
        )
        if ws_member is None:
            raise AppException(
                code="PERMISSION_DENIED",
                message="You do not have access to this workspace.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        if project_id is not None and role is None:
            raise AppException(
                code="PROJECT_NOT_FOUND",
                message="Project not found in this workspace.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if role is None:
            raise AppException(
                code="PERMISSION_DENIED",
                message="No active role assigned for this workspace.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        perm_codes = frozenset(p.code for p in role.permissions)
        if permission_code not in perm_codes:
            raise AppException(
                code="PERMISSION_DENIED",
                message=f"Missing required permission '{permission_code}'.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        return WorkspaceContext(
            user=current_user,
            workspace_id=workspace_id,
            project_id=project_id,
            role_slug=role.slug,
            permissions=perm_codes,
        )

    return _dependency
