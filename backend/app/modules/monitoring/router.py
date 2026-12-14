import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.modules.monitoring.schemas import (
    AlertInstanceOut,
    AlertRuleCreateRequest,
    AlertRuleOut,
    AlertRuleUpdateRequest,
    InfrastructureResourceOut,
    MonitoringCollectionRecordOut,
    MonitoringOverviewOut,
    PrometheusMetricsResponse,
    ResourceDetailOut,
    ResourceInventoryHistoryOut,
)
from app.modules.monitoring.service import MonitoringService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

router = APIRouter(
    prefix="/workspaces/{workspace_id}/projects/{project_id}/monitoring",
    tags=["Monitoring"],
)


@router.get("/overview", response_model=MonitoringOverviewOut)
async def get_monitoring_overview(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("monitoring.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MonitoringOverviewOut:
    """Return real infrastructure health overview for a project."""
    return await MonitoringService(session, workspace_id, settings).get_overview(project_id)


@router.get("/resources", response_model=list[InfrastructureResourceOut])
async def list_monitoring_resources(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    kind: str | None = Query(default=None),
    namespace: str | None = Query(default=None),
    resource_status: str | None = Query(default=None, alias="status"),
    include_deleted: bool = Query(default=False),
    _ctx: WorkspaceContext = Depends(require_permission("infra.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[InfrastructureResourceOut]:
    """List persisted Kubernetes/Docker resources with optional filters."""
    return await MonitoringService(session, workspace_id, settings).list_resources(
        project_id,
        resource_kind=kind,
        namespace=namespace,
        status_filter=resource_status,
        include_deleted=include_deleted,
    )


@router.get("/resources/{resource_id}", response_model=ResourceDetailOut)
async def get_monitoring_resource_detail(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    resource_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("infra.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ResourceDetailOut:
    """Get resource details, state change history, and associated real metrics."""
    return await MonitoringService(session, workspace_id, settings).get_resource_detail(
        project_id, resource_id
    )


@router.get("/history", response_model=list[ResourceInventoryHistoryOut])
async def list_monitoring_history(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    limit: int = Query(default=100, ge=1, le=500),
    _ctx: WorkspaceContext = Depends(require_permission("monitoring.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[ResourceInventoryHistoryOut]:
    """List historical resource state transitions for this project."""
    return await MonitoringService(session, workspace_id, settings).list_history(
        project_id, limit=limit
    )


@router.get("/collections", response_model=list[MonitoringCollectionRecordOut])
async def list_monitoring_collections(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("monitoring.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[MonitoringCollectionRecordOut]:
    """List monitoring collection records and errors."""
    return await MonitoringService(session, workspace_id, settings).list_collection_records(
        project_id
    )


@router.get("/metrics", response_model=PrometheusMetricsResponse)
async def get_monitoring_metrics(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    lookback_minutes: int = Query(default=60, ge=5, le=1440),
    _ctx: WorkspaceContext = Depends(require_permission("monitoring.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PrometheusMetricsResponse:
    """Query CPU and memory time series from Prometheus (never fabricated)."""
    return await MonitoringService(session, workspace_id, settings).get_metrics(
        project_id, lookback_minutes=lookback_minutes
    )


@router.get("/alerts/rules", response_model=list[AlertRuleOut])
async def list_alert_rules(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("monitoring.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[AlertRuleOut]:
    """List monitoring alert rules for this project."""
    return await MonitoringService(session, workspace_id, settings).list_alert_rules(project_id)


@router.post(
    "/alerts/rules",
    response_model=AlertRuleOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_alert_rule(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: AlertRuleCreateRequest,
    ctx: WorkspaceContext = Depends(require_permission("monitoring.manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AlertRuleOut:
    """Create a new monitoring alert rule."""
    return await MonitoringService(session, workspace_id, settings).create_alert_rule(
        project_id, ctx.user.id, payload
    )


@router.patch("/alerts/rules/{rule_id}", response_model=AlertRuleOut)
async def update_alert_rule(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    rule_id: uuid.UUID,
    payload: AlertRuleUpdateRequest,
    _ctx: WorkspaceContext = Depends(require_permission("monitoring.manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AlertRuleOut:
    """Update an existing monitoring alert rule."""
    return await MonitoringService(session, workspace_id, settings).update_alert_rule(
        project_id, rule_id, payload
    )


@router.delete("/alerts/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_alert_rule(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    rule_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("monitoring.manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> None:
    """Delete a monitoring alert rule."""
    await MonitoringService(session, workspace_id, settings).delete_alert_rule(project_id, rule_id)


@router.get("/alerts", response_model=list[AlertInstanceOut])
async def list_alert_instances(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    alert_status: str | None = Query(default=None, alias="status"),
    _ctx: WorkspaceContext = Depends(require_permission("monitoring.read")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[AlertInstanceOut]:
    """List firing and resolved alert instances."""
    return await MonitoringService(session, workspace_id, settings).list_alert_instances(
        project_id, status_filter=alert_status
    )


@router.post("/alerts/evaluate")
async def evaluate_project_alerts(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("monitoring.manage")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, int]:
    """Manually trigger alert rule evaluation against current monitoring state."""
    return await MonitoringService(session, workspace_id, settings).evaluate_alerts(project_id)
