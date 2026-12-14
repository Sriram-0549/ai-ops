import uuid

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.core.rate_limit import rate_limit
from app.db.session import get_db_session
from app.modules.approvals.models import ApprovalRequest
from app.modules.connectors.dependencies import (
    authenticate_connector_token,
    get_current_connector,
    replay_guard,
)
from app.modules.connectors.models import Connector
from app.modules.connectors.schemas import (
    ConnectorCreateRequest,
    ConnectorDetailOut,
    ConnectorEnrollRequest,
    ConnectorEnrollResponse,
    ConnectorExecutionResultRequest,
    ConnectorExecutionResultResponse,
    ConnectorHeartbeatRequest,
    ConnectorHeartbeatResponse,
    ConnectorInventoryReportRequest,
    ConnectorInventoryReportResponse,
    ConnectorOut,
    ConnectorPendingExecutionOut,
    ConnectorPendingExecutionsResponse,
    ConnectorRegistrationResponse,
)
from app.modules.connectors.service import ConnectorService, ConnectorWireService
from app.modules.deployments.connection_context import _supported_actions_for_type
from app.modules.executions.models import ExecutionJob
from app.modules.executions.service import ExecutionService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

management_router = APIRouter(
    prefix="/workspaces/{workspace_id}/projects/{project_id}/connectors",
    tags=["Connectors"],
)

wire_router = APIRouter(prefix="/connectors", tags=["Connector Wire"])


@management_router.get("", response_model=list[ConnectorOut])
async def list_connectors(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("connectors.read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[ConnectorOut]:
    """List infrastructure connectors registered for this project."""
    return await ConnectorService(session, workspace_id).list_connectors(project_id)


@management_router.post(
    "",
    response_model=ConnectorRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_connector(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: ConnectorCreateRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("connectors.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectorRegistrationResponse:
    """Register a project-scoped connector and issue a one-time bootstrap token."""
    return await ConnectorService(session, workspace_id).register_connector(
        project_id=project_id,
        actor_user_id=ctx.user.id,
        payload=payload,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@management_router.get("/{connector_id}", response_model=ConnectorDetailOut)
async def get_connector_detail(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    connector_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("connectors.read")),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectorDetailOut:
    """Inspect connector status, token prefix, and recent connection events."""
    return await ConnectorService(session, workspace_id).get_detail(project_id, connector_id)


@management_router.post("/{connector_id}/rotate", response_model=ConnectorRegistrationResponse)
async def rotate_connector_credentials(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    connector_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("connectors.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectorRegistrationResponse:
    """Revoke active connector credentials and issue a new one-time bootstrap token."""
    return await ConnectorService(session, workspace_id).rotate_credentials(
        project_id=project_id,
        connector_id=connector_id,
        actor_user_id=ctx.user.id,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@management_router.post("/{connector_id}/revoke", response_model=ConnectorOut)
async def revoke_connector(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    connector_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("connectors.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectorOut:
    """Immediately revoke a connector and all its credentials."""
    return await ConnectorService(session, workspace_id).revoke_connector(
        project_id=project_id,
        connector_id=connector_id,
        actor_user_id=ctx.user.id,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@management_router.post("/{connector_id}/deactivate", response_model=ConnectorOut)
async def deactivate_connector(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    connector_id: uuid.UUID,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("connectors.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectorOut:
    """Deactivate a connector while preserving its audit/event history."""
    return await ConnectorService(session, workspace_id).deactivate_connector(
        project_id=project_id,
        connector_id=connector_id,
        actor_user_id=ctx.user.id,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@management_router.delete("/{connector_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connector(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    connector_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("connectors.manage")),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Permanently delete a connector registration."""
    await ConnectorService(session, workspace_id).delete_connector(project_id, connector_id)


# --- Connector Wire Protocol Endpoints ---


@wire_router.post(
    "/enroll",
    response_model=ConnectorEnrollResponse,
    dependencies=[Depends(rate_limit("connector_enroll", "rate_limit_auth_per_minute"))],
)
async def enroll_connector(
    payload: ConnectorEnrollRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> ConnectorEnrollResponse:
    """Exchange a one-time bootstrap token for a connector access token."""
    client_ip = request.client.host if request.client else None
    return await ConnectorWireService(session).enroll(
        payload,
        client_ip=client_ip,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@wire_router.post(
    "/heartbeat",
    response_model=ConnectorHeartbeatResponse,
    dependencies=[Depends(rate_limit("connector_heartbeat", "rate_limit_default_per_minute"))],
)
async def connector_heartbeat(
    payload: ConnectorHeartbeatRequest,
    request: Request,
    connector: Connector = Depends(get_current_connector),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectorHeartbeatResponse:
    """Record a connector heartbeat and optional error status."""
    if payload.nonce:
        await replay_guard.check_and_record(str(connector.id), payload.nonce)
    client_ip = request.client.host if request.client else None
    return await ConnectorWireService(session).process_heartbeat(
        connector,
        payload,
        client_ip=client_ip,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@wire_router.post(
    "/inventory",
    response_model=ConnectorInventoryReportResponse,
    dependencies=[Depends(rate_limit("connector_inventory", "rate_limit_default_per_minute"))],
)
async def connector_inventory(
    payload: ConnectorInventoryReportRequest,
    request: Request,
    connector: Connector = Depends(get_current_connector),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectorInventoryReportResponse:
    """Receive structured read-only infrastructure discovery reports from a connector."""
    if payload.nonce:
        await replay_guard.check_and_record(str(connector.id), payload.nonce)
    return await ConnectorWireService(session).process_inventory_report(
        connector,
        payload,
        correlation_id=getattr(request.state, "correlation_id", None),
    )


@wire_router.websocket("/ws")
async def connector_websocket(
    websocket: WebSocket,
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Outbound persistent WebSocket channel for authenticated connectors."""
    auth_header = websocket.headers.get("authorization", "")
    if not auth_header.lower().startswith("bearer "):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    raw_token = auth_header.split(" ", 1)[1].strip()
    x_connector_id = websocket.headers.get("x-connector-id")
    try:
        connector = await authenticate_connector_token(
            raw_token,
            session,
            x_connector_id=x_connector_id,
        )
    except AppException:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    wire = ConnectorWireService(session)
    client_ip = websocket.client.host if websocket.client else None

    try:
        while True:
            data = await websocket.receive_json()
            frame_type = data.get("type")
            if frame_type == "heartbeat":
                hb_payload = ConnectorHeartbeatRequest(
                    agent_version=data.get("agent_version"),
                    status="error" if data.get("status") == "error" else "connected",
                    error_message=data.get("error_message"),
                    nonce=data.get("nonce"),
                )
                if hb_payload.nonce:
                    await replay_guard.check_and_record(str(connector.id), hb_payload.nonce)
                res = await wire.process_heartbeat(connector, hb_payload, client_ip=client_ip)
                await websocket.send_json(
                    {
                        "type": "heartbeat.ack",
                        "connector_id": str(res.connector_id),
                        "status": res.status,
                        "server_time": res.server_time.isoformat(),
                    }
                )
            else:
                await websocket.send_json(
                    {
                        "type": "error",
                        "code": "UNSUPPORTED_FRAME",
                        "message": f"Unsupported frame type '{frame_type}'.",
                    }
                )
    except WebSocketDisconnect:
        return
    except AppException as exc:
        await websocket.send_json({"type": "error", "code": exc.code, "message": exc.message})
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)


@wire_router.get(
    "/executions/pending",
    response_model=ConnectorPendingExecutionsResponse,
    dependencies=[Depends(rate_limit("connector_exec_poll", "rate_limit_default_per_minute"))],
)
async def poll_pending_executions(
    connector: Connector = Depends(get_current_connector),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectorPendingExecutionsResponse:
    """Return authorized, approved queued Kubernetes jobs scoped to this connector's project."""
    if not connector.is_active or connector.status != "connected":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Connector must be active and connected to claim execution jobs.",
        )

    allowed_actions = _supported_actions_for_type(connector.connector_type)
    if not allowed_actions:
        return ConnectorPendingExecutionsResponse(
            connector_id=connector.id,
            project_id=connector.project_id,
            jobs=[],
        )

    rows = (
        await session.execute(
            select(ExecutionJob)
            .where(
                ExecutionJob.workspace_id == connector.workspace_id,
                ExecutionJob.project_id == connector.project_id,
                ExecutionJob.adapter_mode == "kubernetes",
                ExecutionJob.status == "queued",
                ExecutionJob.action_name.in_(allowed_actions),
            )
            .order_by(ExecutionJob.created_at.asc())
            .limit(10)
        )
    ).scalars().all()

    claimed: list[ConnectorPendingExecutionOut] = []
    for job in rows:
        target_ns = (job.validated_parameters_json or {}).get("namespace")
        if (
            connector.allowed_namespaces
            and target_ns
            and target_ns not in connector.allowed_namespaces
        ):
            continue

        approval = (
            await session.execute(
                select(ApprovalRequest).where(
                    ApprovalRequest.id == job.approval_request_id,
                    ApprovalRequest.status == "approved",
                )
            )
        ).scalar_one_or_none()
        if not approval:
            continue

        res = await session.execute(
            update(ExecutionJob)
            .where(ExecutionJob.id == job.id, ExecutionJob.status == "queued")
            .values(status="running")
        )
        if res.rowcount != 1:
            continue

        claimed.append(
            ConnectorPendingExecutionOut(
                job_id=job.id,
                project_id=job.project_id,
                approval_request_id=job.approval_request_id,
                action_name=job.action_name,
                resource_type=job.resource_type,
                parameters=job.validated_parameters_json,
                allowed_namespaces=list(connector.allowed_namespaces or []),
                snapshot_sha256=job.snapshot_sha256,
            )
        )

    await session.commit()
    return ConnectorPendingExecutionsResponse(
        connector_id=connector.id,
        project_id=connector.project_id,
        jobs=claimed,
    )


@wire_router.post(
    "/executions/{job_id}/result",
    response_model=ConnectorExecutionResultResponse,
    dependencies=[Depends(rate_limit("connector_exec_result", "rate_limit_default_per_minute"))],
)
async def submit_connector_execution_result(
    job_id: uuid.UUID,
    payload: ConnectorExecutionResultRequest,
    request: Request,
    connector: Connector = Depends(get_current_connector),
    session: AsyncSession = Depends(get_db_session),
) -> ConnectorExecutionResultResponse:
    """Persist real Kubernetes execution and rollout verification result from connector."""
    if not connector.is_active or connector.status == "revoked":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Revoked or inactive connector cannot report execution results.",
        )

    svc = ExecutionService(session, connector.workspace_id)
    job = await svc.complete_connector_execution(
        project_id=connector.project_id,
        job_id=job_id,
        connector_id=connector.id,
        completed=payload.completed,
        verified=payload.verified,
        output_summary=payload.output_summary,
        error=payload.error,
        verification_summary=payload.verification_summary,
        verification_details=payload.verification_details,
        correlation_id=getattr(request.state, "correlation_id", None),
    )
    return ConnectorExecutionResultResponse(
        job_id=job.id,
        status=job.status,
        verification_status=job.verification_status,
    )
