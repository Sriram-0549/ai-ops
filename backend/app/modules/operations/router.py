import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.modules.deployments.schemas import GovernedOperationSubmitOut
from app.modules.operations.schemas import (
    OperationsOverviewOut,
    RestartWorkloadRequest,
    ScaleWorkloadRequest,
)
from app.modules.operations.service import OperationsService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

router = APIRouter(
    prefix="/workspaces/{workspace_id}/projects/{project_id}/operations",
    tags=["Scaling & Operations"],
)


@router.get("/overview", response_model=OperationsOverviewOut)
async def get_operations_overview(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("deployments.read")),
    session: AsyncSession = Depends(get_db_session),
) -> OperationsOverviewOut:
    return await OperationsService(session, workspace_id).get_overview(project_id)


@router.post("/scale", response_model=GovernedOperationSubmitOut, status_code=201)
async def propose_workload_scale(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: ScaleWorkloadRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("operations.operate")),
    session: AsyncSession = Depends(get_db_session),
) -> GovernedOperationSubmitOut:
    return await OperationsService(session, workspace_id).propose_scale(
        project_id=project_id,
        payload=payload,
        actor_user_id=ctx.user.id,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.post("/restart", response_model=GovernedOperationSubmitOut, status_code=201)
async def propose_workload_restart(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: RestartWorkloadRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("operations.operate")),
    session: AsyncSession = Depends(get_db_session),
) -> GovernedOperationSubmitOut:
    return await OperationsService(session, workspace_id).propose_restart(
        project_id=project_id,
        payload=payload,
        actor_user_id=ctx.user.id,
        correlation_id=getattr(request.state, "correlation_id", None),
    )
