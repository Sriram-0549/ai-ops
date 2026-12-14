import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.modules.deployments.schemas import (
    DeploymentsOverviewOut,
    DeployVersionRequest,
    GovernedOperationSubmitOut,
    RollbackDeploymentRequest,
)
from app.modules.deployments.service import DeploymentService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

router = APIRouter(
    prefix="/workspaces/{workspace_id}/projects/{project_id}/deployments",
    tags=["Deployments & Rollbacks"],
)


@router.get("/overview", response_model=DeploymentsOverviewOut)
async def get_deployments_overview(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("deployments.read")),
    session: AsyncSession = Depends(get_db_session),
) -> DeploymentsOverviewOut:
    return await DeploymentService(session, workspace_id).get_overview(project_id)


@router.post("/deploy", response_model=GovernedOperationSubmitOut, status_code=201)
async def propose_deployment_version(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: DeployVersionRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("deployments.operate")),
    session: AsyncSession = Depends(get_db_session),
) -> GovernedOperationSubmitOut:
    return await DeploymentService(session, workspace_id).propose_deploy_version(
        project_id=project_id,
        payload=payload,
        actor_user_id=ctx.user.id,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.post("/rollback", response_model=GovernedOperationSubmitOut, status_code=201)
async def propose_deployment_rollback(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: RollbackDeploymentRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("deployments.operate")),
    session: AsyncSession = Depends(get_db_session),
) -> GovernedOperationSubmitOut:
    return await DeploymentService(session, workspace_id).propose_rollback(
        project_id=project_id,
        payload=payload,
        actor_user_id=ctx.user.id,
        correlation_id=getattr(request.state, "correlation_id", None),
    )
