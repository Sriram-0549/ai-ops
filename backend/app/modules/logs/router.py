import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.rate_limit import rate_limit
from app.db.session import get_db_session
from app.modules.connectors.dependencies import get_current_connector, replay_guard
from app.modules.connectors.models import Connector
from app.modules.logs.schemas import (
    EventBatchIngestRequest,
    EventBatchIngestResponse,
    LogBatchIngestRequest,
    LogBatchIngestResponse,
    LogEntryOut,
    LogsStatusSummaryOut,
    LokiQueryResponseOut,
    PaginatedEventsOut,
    PaginatedLogsOut,
)
from app.modules.logs.service import LogsService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

management_router = APIRouter(
    prefix="/workspaces/{workspace_id}/projects/{project_id}/logs",
    tags=["Logs"],
)

wire_router = APIRouter(prefix="/connectors", tags=["Connector Wire"])


@management_router.get("", response_model=PaginatedLogsOut)
async def search_logs(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    severity: str | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    namespace: str | None = Query(default=None),
    pod: str | None = Query(default=None),
    container: str | None = Query(default=None),
    source: str | None = Query(default=None),
    correlation_id: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _ctx: WorkspaceContext = Depends(require_permission("logs.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PaginatedLogsOut:
    """Search and filter persisted untrusted logs for a project."""
    return await LogsService(session, workspace_id, settings).search_logs(
        project_id,
        severity=severity,
        start_time=start_time,
        end_time=end_time,
        namespace=namespace,
        pod=pod,
        container=container,
        source=source,
        correlation_id=correlation_id,
        q=q,
        limit=limit,
        offset=offset,
    )


@management_router.get("/events", response_model=PaginatedEventsOut)
async def list_kubernetes_events(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    event_type: str | None = Query(default=None),
    reason: str | None = Query(default=None),
    namespace: str | None = Query(default=None),
    resource_name: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _ctx: WorkspaceContext = Depends(require_permission("logs.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PaginatedEventsOut:
    """List and filter persisted Kubernetes events for a project."""
    return await LogsService(session, workspace_id, settings).search_events(
        project_id,
        event_type=event_type,
        reason=reason,
        namespace=namespace,
        resource_name=resource_name,
        q=q,
        limit=limit,
        offset=offset,
    )


@management_router.get("/status", response_model=LogsStatusSummaryOut)
async def get_logs_status(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("logs.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> LogsStatusSummaryOut:
    """Return log/event ingestion status and Loki provider availability."""
    return await LogsService(session, workspace_id, settings).get_status_summary(project_id)


@management_router.get("/loki", response_model=LokiQueryResponseOut)
async def query_loki_logs(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    namespace: str | None = Query(default=None),
    lookback_minutes: int = Query(default=60, ge=5, le=1440),
    limit: int = Query(default=100, ge=1, le=200),
    _ctx: WorkspaceContext = Depends(require_permission("logs.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> LokiQueryResponseOut:
    """Query configured Loki endpoint (returns unavailable if not configured)."""
    return await LogsService(session, workspace_id, settings).query_loki(
        project_id,
        namespace=namespace,
        lookback_minutes=lookback_minutes,
        limit=limit,
    )


@management_router.get("/{log_id}", response_model=LogEntryOut)
async def get_log_detail(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    log_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("logs.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> LogEntryOut:
    """Retrieve a single log entry by ID."""
    return await LogsService(session, workspace_id, settings).get_log_detail(project_id, log_id)


# --- Connector Wire Ingestion Endpoints ---


@wire_router.post(
    "/logs",
    response_model=LogBatchIngestResponse,
    dependencies=[Depends(rate_limit("connector_logs", "rate_limit_default_per_minute"))],
)
async def ingest_connector_logs(
    payload: LogBatchIngestRequest,
    request: Request,
    connector: Connector = Depends(get_current_connector),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> LogBatchIngestResponse:
    """Ingest a bounded batch of sanitized logs from an authenticated connector."""
    if payload.nonce:
        await replay_guard.check_and_record(str(connector.id), payload.nonce)
    return await LogsService(session, connector.workspace_id, settings).ingest_log_batch(
        connector,
        payload,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@wire_router.post(
    "/events",
    response_model=EventBatchIngestResponse,
    dependencies=[Depends(rate_limit("connector_events", "rate_limit_default_per_minute"))],
)
async def ingest_connector_events(
    payload: EventBatchIngestRequest,
    request: Request,
    connector: Connector = Depends(get_current_connector),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> EventBatchIngestResponse:
    """Ingest a bounded batch of Kubernetes events from an authenticated connector."""
    if payload.nonce:
        await replay_guard.check_and_record(str(connector.id), payload.nonce)
    return await LogsService(session, connector.workspace_id, settings).ingest_event_batch(
        connector,
        payload,
        correlation_id=getattr(request.state, "correlation_id", None),
    )
