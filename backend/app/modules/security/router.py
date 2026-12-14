import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit
from app.db.session import get_db_session
from app.modules.rbac.dependencies import WorkspaceContext, require_permission
from app.modules.security.schemas import (
    SecretCreateRequest,
    SecretListOut,
    SecretMetadataOut,
    SecretRevealOut,
    SecretUpdateRequest,
    VaultStatusOut,
)
from app.modules.security.service import SecretVaultService

router = APIRouter(
    prefix="/workspaces/{workspace_id}/security/secrets",
    tags=["Secrets Vault"],
)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None) or request.headers.get("X-Request-ID")


@router.get("/status", response_model=VaultStatusOut)
async def get_vault_status(
    workspace_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("security.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> VaultStatusOut:
    """Report encryption vault configuration status without exposing key material."""
    return SecretVaultService(session, workspace_id, settings).get_status()


@router.get("", response_model=SecretListOut)
async def list_secrets(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID | None = Query(default=None),
    include_revoked: bool = Query(default=True),
    _ctx: WorkspaceContext = Depends(require_permission("security.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SecretListOut:
    """List encrypted secret metadata (never returns plaintext or ciphertext)."""
    return await SecretVaultService(session, workspace_id, settings).list_secrets(
        project_id=project_id,
        include_revoked=include_revoked,
    )


@router.post(
    "",
    response_model=SecretMetadataOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("secrets_manage"))],
)
async def create_secret(
    workspace_id: uuid.UUID,
    payload: SecretCreateRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("security.manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SecretMetadataOut:
    """Encrypt and store a new workspace- or project-scoped secret."""
    return await SecretVaultService(session, workspace_id, settings).create_secret(
        payload=payload,
        actor_user_id=ctx.user.id,
        correlation_id=_correlation_id(request),
    )


@router.post(
    "/{secret_id}/reveal",
    response_model=SecretRevealOut,
    dependencies=[Depends(rate_limit("secrets_reveal"))],
)
async def reveal_secret(
    workspace_id: uuid.UUID,
    secret_id: uuid.UUID,
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    ctx: WorkspaceContext = Depends(require_permission("security.manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SecretRevealOut:
    """Authenticate and decrypt a secret for an authorized security.manage user."""
    return await SecretVaultService(session, workspace_id, settings).reveal_secret(
        secret_id=secret_id,
        project_id=project_id,
        actor_user_id=ctx.user.id,
        correlation_id=_correlation_id(request),
    )


@router.patch(
    "/{secret_id}",
    response_model=SecretMetadataOut,
    dependencies=[Depends(rate_limit("secrets_manage"))],
)
async def update_secret(
    workspace_id: uuid.UUID,
    secret_id: uuid.UUID,
    payload: SecretUpdateRequest,
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    ctx: WorkspaceContext = Depends(require_permission("security.manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SecretMetadataOut:
    """Update secret metadata or rotate encrypted secret value."""
    return await SecretVaultService(session, workspace_id, settings).update_secret(
        secret_id=secret_id,
        project_id=project_id,
        payload=payload,
        actor_user_id=ctx.user.id,
        correlation_id=_correlation_id(request),
    )


@router.post(
    "/{secret_id}/revoke",
    response_model=SecretMetadataOut,
    dependencies=[Depends(rate_limit("secrets_manage"))],
)
async def revoke_secret(
    workspace_id: uuid.UUID,
    secret_id: uuid.UUID,
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    ctx: WorkspaceContext = Depends(require_permission("security.manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SecretMetadataOut:
    """Revoke a secret and wipe its encrypted payload."""
    return await SecretVaultService(session, workspace_id, settings).revoke_secret(
        secret_id=secret_id,
        project_id=project_id,
        actor_user_id=ctx.user.id,
        correlation_id=_correlation_id(request),
    )


@router.delete(
    "/{secret_id}",
    response_model=SecretMetadataOut,
    dependencies=[Depends(rate_limit("secrets_manage"))],
)
async def delete_secret(
    workspace_id: uuid.UUID,
    secret_id: uuid.UUID,
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    ctx: WorkspaceContext = Depends(require_permission("security.manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SecretMetadataOut:
    """Revoke and clear a secret via DELETE."""
    return await SecretVaultService(session, workspace_id, settings).revoke_secret(
        secret_id=secret_id,
        project_id=project_id,
        actor_user_id=ctx.user.id,
        correlation_id=_correlation_id(request),
    )
