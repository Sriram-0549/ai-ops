import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit
from app.db.session import get_db_session
from app.modules.ai_agent.schemas import (
    AIInvestigationDetailOut,
    AIInvestigationOut,
    AIProviderStatusOut,
    CreateProposalRequest,
    PaginatedInvestigationsOut,
    PaginatedProposalsOut,
    ProposalAuditEventOut,
    ProposalDecisionRequest,
    RemediationProposalOut,
    StartInvestigationRequest,
)
from app.modules.ai_agent.service import AIAgentService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

router = APIRouter(
    prefix="/workspaces/{workspace_id}/projects/{project_id}/ai",
    tags=["AI Agent"],
)


@router.get("/status", response_model=AIProviderStatusOut)
async def get_ai_status(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("ai.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AIProviderStatusOut:
    """Return AI provider configuration and availability status."""
    svc = AIAgentService(session, workspace_id, settings)
    await svc._require_project(project_id)
    return svc.get_provider_status()


@router.post(
    "/investigations",
    response_model=AIInvestigationDetailOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("ai_investigate", "rate_limit_ai_per_minute"))],
)
async def start_investigation(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: StartInvestigationRequest,
    ctx: WorkspaceContext = Depends(require_permission("ai.investigate")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AIInvestigationDetailOut:
    """Run a structured, read-only AI DevOps investigation for this project."""
    return await AIAgentService(session, workspace_id, settings).start_investigation(
        project_id=project_id,
        actor_user_id=ctx.user.id,
        payload=payload,
    )


@router.get("/investigations", response_model=PaginatedInvestigationsOut)
async def list_investigations(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _ctx: WorkspaceContext = Depends(require_permission("ai.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PaginatedInvestigationsOut:
    """List AI investigations for this project."""
    return await AIAgentService(session, workspace_id, settings).list_investigations(
        project_id, limit=limit, offset=offset
    )


@router.get("/investigations/{investigation_id}", response_model=AIInvestigationDetailOut)
async def get_investigation_detail(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    investigation_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("ai.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AIInvestigationDetailOut:
    """Retrieve investigation diagnosis, findings, and read-only tool evidence."""
    return await AIAgentService(session, workspace_id, settings).get_investigation_detail(
        project_id, investigation_id
    )


@router.post("/investigations/{investigation_id}/cancel", response_model=AIInvestigationOut)
async def cancel_investigation(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    investigation_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("ai.investigate")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AIInvestigationOut:
    """Cancel an active AI investigation."""
    return await AIAgentService(session, workspace_id, settings).cancel_investigation(
        project_id, investigation_id
    )


@router.get("/proposals", response_model=PaginatedProposalsOut)
async def list_proposals(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    proposal_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _ctx: WorkspaceContext = Depends(require_permission("approvals.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PaginatedProposalsOut:
    """List remediation proposals for this project."""
    return await AIAgentService(session, workspace_id, settings).list_proposals(
        project_id, status_filter=proposal_status, limit=limit, offset=offset
    )


@router.post(
    "/proposals",
    response_model=RemediationProposalOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_proposal(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: CreateProposalRequest,
    ctx: WorkspaceContext = Depends(require_permission("approvals.request")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> RemediationProposalOut:
    """Create a human-gated remediation proposal (never executes automatically)."""
    return await AIAgentService(session, workspace_id, settings).create_proposal(
        project_id=project_id,
        actor_user_id=ctx.user.id,
        payload=payload,
    )


@router.post(
    "/proposals/{proposal_id}/approve",
    response_model=RemediationProposalOut,
    deprecated=True,
)
async def approve_proposal(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    proposal_id: uuid.UUID,
    payload: ProposalDecisionRequest,
    ctx: WorkspaceContext = Depends(require_permission("approvals.decide")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> RemediationProposalOut:
    """Retired legacy endpoint. Use POST /approvals and POST /approvals/{id}/approve."""
    return await AIAgentService(session, workspace_id, settings).decide_proposal(
        project_id=project_id,
        proposal_id=proposal_id,
        actor_user_id=ctx.user.id,
        decision="approved",
        payload=payload,
    )


@router.post(
    "/proposals/{proposal_id}/reject",
    response_model=RemediationProposalOut,
    deprecated=True,
)
async def reject_proposal(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    proposal_id: uuid.UUID,
    payload: ProposalDecisionRequest,
    ctx: WorkspaceContext = Depends(require_permission("approvals.decide")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> RemediationProposalOut:
    """Retired legacy endpoint. Use POST /approvals and POST /approvals/{id}/reject."""
    return await AIAgentService(session, workspace_id, settings).decide_proposal(
        project_id=project_id,
        proposal_id=proposal_id,
        actor_user_id=ctx.user.id,
        decision="rejected",
        payload=payload,
    )


@router.get("/proposals/{proposal_id}/audit", response_model=list[ProposalAuditEventOut])
async def list_proposal_audit(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    proposal_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("approvals.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[ProposalAuditEventOut]:
    """View approval/rejection audit history for a remediation proposal."""
    return await AIAgentService(session, workspace_id, settings).list_proposal_audit(
        project_id, proposal_id
    )
