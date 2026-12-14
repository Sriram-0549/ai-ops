import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit
from app.db.session import get_db_session
from app.modules.ai_agent.schemas import AIInvestigationDetailOut
from app.modules.incidents.schemas import (
    IncidentActionNoteRequest,
    IncidentAssignRequest,
    IncidentCreateRequest,
    IncidentEvidenceBundleOut,
    IncidentEvidenceRefOut,
    IncidentLinkEvidenceRequest,
    IncidentOut,
    IncidentOverviewOut,
    IncidentResolveRequest,
    IncidentTimelineEventOut,
    IncidentUpdateRequest,
    PaginatedIncidentsOut,
)
from app.modules.incidents.service import IncidentService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

router = APIRouter(
    prefix="/workspaces/{workspace_id}/projects/{project_id}/incidents",
    tags=["Incidents"],
)


@router.get("/overview", response_model=IncidentOverviewOut)
async def get_incidents_overview(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("incidents.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentOverviewOut:
    """Return incident status and severity summary counts for this project."""
    return await IncidentService(session, workspace_id, settings).get_overview(project_id)


@router.get("", response_model=PaginatedIncidentsOut)
async def list_incidents(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_status: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    assigned_to: uuid.UUID | None = Query(default=None),
    source: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _ctx: WorkspaceContext = Depends(require_permission("incidents.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PaginatedIncidentsOut:
    """List and filter incidents in this project."""
    return await IncidentService(session, workspace_id, settings).list_incidents(
        project_id,
        status_filter=incident_status,
        severity=severity,
        assigned_to=assigned_to,
        source=source,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=IncidentOut, status_code=status.HTTP_201_CREATED)
async def create_incident(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: IncidentCreateRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("incidents.write")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentOut:
    """Create a manual incident."""
    return await IncidentService(session, workspace_id, settings).create_manual_incident(
        project_id=project_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.get("/{incident_id}", response_model=IncidentOut)
async def get_incident(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("incidents.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentOut:
    """Retrieve incident details."""
    return await IncidentService(session, workspace_id, settings).get_incident(
        project_id, incident_id
    )


@router.patch("/{incident_id}", response_model=IncidentOut)
async def update_incident(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    payload: IncidentUpdateRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("incidents.write")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentOut:
    """Update incident title, description, severity, or move to investigating."""
    return await IncidentService(session, workspace_id, settings).update_incident(
        project_id=project_id,
        incident_id=incident_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.post("/{incident_id}/acknowledge", response_model=IncidentOut)
async def acknowledge_incident(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    request: Request,
    payload: IncidentActionNoteRequest | None = None,
    ctx: WorkspaceContext = Depends(require_permission("incidents.write")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentOut:
    """Acknowledge an open incident."""
    return await IncidentService(session, workspace_id, settings).acknowledge_incident(
        project_id=project_id,
        incident_id=incident_id,
        actor_user_id=ctx.user.id,
        note=payload.note if payload else None,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.post("/{incident_id}/assign", response_model=IncidentOut)
async def assign_incident(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    payload: IncidentAssignRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("incidents.assign")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentOut:
    """Assign or unassign an incident to an active workspace member."""
    return await IncidentService(session, workspace_id, settings).assign_incident(
        project_id=project_id,
        incident_id=incident_id,
        actor_user_id=ctx.user.id,
        assignee_id=payload.assigned_to,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.post("/{incident_id}/resolve", response_model=IncidentOut)
async def resolve_incident(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    payload: IncidentResolveRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("incidents.resolve")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentOut:
    """Resolve an incident with a resolution summary."""
    return await IncidentService(session, workspace_id, settings).resolve_incident(
        project_id=project_id,
        incident_id=incident_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.post("/{incident_id}/close", response_model=IncidentOut)
async def close_incident(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    request: Request,
    payload: IncidentActionNoteRequest | None = None,
    ctx: WorkspaceContext = Depends(require_permission("incidents.close")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentOut:
    """Close an incident."""
    return await IncidentService(session, workspace_id, settings).close_incident(
        project_id=project_id,
        incident_id=incident_id,
        actor_user_id=ctx.user.id,
        note=payload.note if payload else None,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.post("/{incident_id}/reopen", response_model=IncidentOut)
async def reopen_incident(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    request: Request,
    payload: IncidentActionNoteRequest | None = None,
    ctx: WorkspaceContext = Depends(require_permission("incidents.write")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentOut:
    """Reopen a resolved incident."""
    return await IncidentService(session, workspace_id, settings).reopen_incident(
        project_id=project_id,
        incident_id=incident_id,
        actor_user_id=ctx.user.id,
        note=payload.note if payload else None,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.get("/{incident_id}/timeline", response_model=list[IncidentTimelineEventOut])
async def get_incident_timeline(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("incidents.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[IncidentTimelineEventOut]:
    """Return the append-only incident timeline."""
    return await IncidentService(session, workspace_id, settings).list_timeline(
        project_id, incident_id
    )


@router.get("/{incident_id}/evidence", response_model=IncidentEvidenceBundleOut)
async def get_incident_evidence(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("incidents.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentEvidenceBundleOut:
    """Retrieve all linked monitoring, log, event, and AI evidence for an incident."""
    return await IncidentService(session, workspace_id, settings).get_evidence(
        project_id, incident_id
    )


@router.post(
    "/{incident_id}/evidence",
    response_model=IncidentEvidenceRefOut,
    status_code=status.HTTP_201_CREATED,
)
async def link_incident_evidence(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    payload: IncidentLinkEvidenceRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("incidents.write")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentEvidenceRefOut:
    """Link an existing project alert, resource, log, event, or investigation to an incident."""
    return await IncidentService(session, workspace_id, settings).link_evidence(
        project_id=project_id,
        incident_id=incident_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.post(
    "/{incident_id}/investigations",
    response_model=AIInvestigationDetailOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("ai_investigate", "rate_limit_ai_per_minute"))],
)
async def start_incident_investigation(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("ai.investigate")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AIInvestigationDetailOut:
    """Trigger a read-only AI investigation from an incident and link it."""
    return await IncidentService(session, workspace_id, settings).start_investigation_for_incident(
        project_id=project_id,
        incident_id=incident_id,
        actor_user_id=ctx.user.id,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@router.post(
    "/{incident_id}/investigations/{investigation_id}/link",
    response_model=IncidentEvidenceRefOut,
)
async def link_existing_investigation(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    investigation_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("incidents.write")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> IncidentEvidenceRefOut:
    """Link an existing AI investigation to this incident."""
    return await IncidentService(session, workspace_id, settings).link_evidence(
        project_id=project_id,
        incident_id=incident_id,
        actor_user_id=ctx.user.id,
        payload=IncidentLinkEvidenceRequest(
            evidence_type="investigation",
            reference_id=investigation_id,
            note="Linked existing AI investigation",
        ),
        correlation_id=getattr(request.state, "correlation_id", None),
    )
