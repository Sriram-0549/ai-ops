import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit
from app.db.session import get_db_session
from app.modules.executions.adapter import (
    ConnectorQueuedExecutionAdapter,
    ExecutionAdapter,
    MockExecutionAdapter,
)
from app.modules.executions.schemas import (
    ActionSpecOut,
    ExecutionAuditEventOut,
    ExecutionCancelRequest,
    ExecutionJobOut,
    ExecutionListOut,
    ExecutionOverviewOut,
    ExecutionTriggerRequest,
)
from app.modules.executions.service import ExecutionService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

router = APIRouter(
    prefix="/workspaces/{workspace_id}/projects/{project_id}/executions",
    tags=["Executions"],
)


def get_execution_adapter(cfg: Settings = Depends(get_settings)) -> ExecutionAdapter:
    if cfg.execution_adapter_mode == "kubernetes":
        return ConnectorQueuedExecutionAdapter()
    return MockExecutionAdapter()


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None) or request.headers.get("X-Request-ID")


@router.get("/overview", response_model=ExecutionOverviewOut)
async def get_executions_overview(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("executions.read")),
    session: AsyncSession = Depends(get_db_session),
) -> ExecutionOverviewOut:
    """Return execution status summary counts for this project."""
    return await ExecutionService(session, workspace_id).get_overview(project_id)


@router.get("/actions", response_model=list[ActionSpecOut])
async def list_allowlisted_actions(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("executions.read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[ActionSpecOut]:
    """List the strict allowlist of executable actions and their policies."""
    return await ExecutionService(session, workspace_id).list_actions()


@router.post(
    "",
    response_model=ExecutionJobOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("executions_run"))],
)
async def trigger_execution(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: ExecutionTriggerRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("executions.run")),
    session: AsyncSession = Depends(get_db_session),
    adapter: ExecutionAdapter = Depends(get_execution_adapter),
) -> ExecutionJobOut:
    """Validate a formal approval and execute an allowlisted action via safe adapter."""
    job = await ExecutionService(session, workspace_id, adapter=adapter).trigger_execution(
        project_id=project_id,
        payload=payload,
        actor_user_id=ctx.user.id,
        actor_permissions=set(ctx.permissions),
        correlation_id=_correlation_id(request),
    )
    return ExecutionJobOut.model_validate(job)


@router.get("", response_model=ExecutionListOut)
async def list_executions(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    exec_status: str | None = Query(default=None, alias="status"),
    approval_request_id: uuid.UUID | None = Query(default=None),
    incident_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _ctx: WorkspaceContext = Depends(require_permission("executions.read")),
    session: AsyncSession = Depends(get_db_session),
) -> ExecutionListOut:
    """List execution jobs in this project."""
    return await ExecutionService(session, workspace_id).list_jobs(
        project_id,
        status_filter=exec_status,
        approval_request_id=approval_request_id,
        incident_id=incident_id,
        limit=limit,
        offset=offset,
    )


@router.get("/{execution_id}", response_model=ExecutionJobOut)
async def get_execution(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    execution_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("executions.read")),
    session: AsyncSession = Depends(get_db_session),
) -> ExecutionJobOut:
    """Retrieve a single execution job."""
    job = await ExecutionService(session, workspace_id).get_job(project_id, execution_id)
    return ExecutionJobOut.model_validate(job)


@router.get("/{execution_id}/audit", response_model=list[ExecutionAuditEventOut])
async def get_execution_audit(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    execution_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("executions.read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[ExecutionAuditEventOut]:
    """Retrieve append-only execution audit events."""
    events = await ExecutionService(session, workspace_id).get_audit(project_id, execution_id)
    return [ExecutionAuditEventOut.model_validate(e) for e in events]


@router.post(
    "/{execution_id}/cancel",
    response_model=ExecutionJobOut,
    dependencies=[Depends(rate_limit("executions_run"))],
)
async def cancel_execution(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    execution_id: uuid.UUID,
    payload: ExecutionCancelRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("executions.run")),
    session: AsyncSession = Depends(get_db_session),
) -> ExecutionJobOut:
    """Cancel an execution job that has not started running."""
    job = await ExecutionService(session, workspace_id).cancel_execution(
        project_id=project_id,
        execution_id=execution_id,
        reason=payload.reason,
        actor_user_id=ctx.user.id,
        correlation_id=_correlation_id(request),
    )
    return ExecutionJobOut.model_validate(job)
