import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppException
from app.core.security import hash_token
from app.modules.connectors.models import Connector, ConnectorEvent, ConnectorToken
from app.modules.connectors.repository import (
    ConnectorTenantRepository,
    ConnectorWireRepository,
)
from app.modules.connectors.schemas import (
    ConnectorCreateRequest,
    ConnectorDetailOut,
    ConnectorEnrollRequest,
    ConnectorEnrollResponse,
    ConnectorEventOut,
    ConnectorHeartbeatRequest,
    ConnectorHeartbeatResponse,
    ConnectorInventoryReportRequest,
    ConnectorInventoryReportResponse,
    ConnectorOut,
    ConnectorRegistrationResponse,
    can_transition,
)
from app.modules.monitoring.service import MonitoringService
from app.modules.projects.repository import ProjectTenantRepository

BOOTSTRAP_TTL_MINUTES = 15
ACCESS_TOKEN_TTL_DAYS = 90
HEARTBEAT_TIMEOUT_SECONDS = 90


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _generate_bootstrap_token() -> tuple[str, str]:
    raw = f"nx_boot_{secrets.token_urlsafe(36)}"
    return raw, raw[:16]


def _generate_access_token() -> tuple[str, str]:
    raw = f"nx_conn_{secrets.token_urlsafe(36)}"
    return raw, raw[:16]


class ConnectorService:
    """Business logic for project connector registration, lifecycle, and credentials."""

    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.repo = ConnectorTenantRepository(session, workspace_id)
        self.projects = ProjectTenantRepository(session, workspace_id)

    async def _require_project(self, project_id: uuid.UUID):
        project = await self.projects.get_by_id(project_id)
        if project is None:
            raise AppException(
                code="PROJECT_NOT_FOUND",
                message="Project not found in this workspace.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return project

    def _record_event(
        self,
        connector: Connector,
        *,
        event_type: str,
        actor_type: str,
        actor_id: str | None,
        message: str,
        correlation_id: str | None = None,
        metadata: dict | None = None,
    ) -> None:
        self.session.add(
            ConnectorEvent(
                workspace_id=connector.workspace_id,
                project_id=connector.project_id,
                connector_id=connector.id,
                event_type=event_type,
                actor_type=actor_type,
                actor_id=actor_id,
                correlation_id=correlation_id,
                message=message,
                metadata_json=metadata or {},
            )
        )

    async def _reconcile_timeout(self, connector: Connector) -> bool:
        if connector.status == "connected" and connector.last_heartbeat_at is not None:
            age = (
                datetime.now(timezone.utc) - _ensure_utc(connector.last_heartbeat_at)
            ).total_seconds()
            if age > HEARTBEAT_TIMEOUT_SECONDS:
                connector.status = "disconnected"
                self._record_event(
                    connector,
                    event_type="connector.disconnected",
                    actor_type="system",
                    actor_id=None,
                    message=f"Heartbeat timed out after {int(age)}s.",
                )
                return True
        return False

    async def list_connectors(self, project_id: uuid.UUID) -> list[ConnectorOut]:
        await self._require_project(project_id)
        connectors = await self.repo.list_for_project(project_id, include_inactive=True)
        changed = False
        for c in connectors:
            if await self._reconcile_timeout(c):
                changed = True
        if changed:
            await self.session.commit()
        return [ConnectorOut.model_validate(c) for c in connectors]

    async def register_connector(
        self,
        *,
        project_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: ConnectorCreateRequest,
        correlation_id: str | None = None,
    ) -> ConnectorRegistrationResponse:
        project = await self._require_project(project_id)
        name = payload.name.strip()
        if await self.repo.get_by_name(project_id, name) is not None:
            raise AppException(
                code="CONNECTOR_NAME_EXISTS",
                message=f"A connector named '{name}' already exists in this project.",
                status_code=status.HTTP_409_CONFLICT,
            )

        namespaces = payload.allowed_namespaces
        if not namespaces and project.primary_namespace:
            namespaces = [project.primary_namespace]

        connector = Connector(
            workspace_id=self.workspace_id,
            project_id=project_id,
            name=name,
            connector_type=payload.connector_type,
            allowed_namespaces=namespaces,
            capabilities=payload.capabilities,
            status="pending",
            is_active=True,
            created_by=actor_user_id,
        )
        self.session.add(connector)
        await self.session.flush()

        raw_boot, prefix = _generate_bootstrap_token()
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=BOOTSTRAP_TTL_MINUTES)
        self.session.add(
            ConnectorToken(
                workspace_id=self.workspace_id,
                connector_id=connector.id,
                token_type="bootstrap",
                token_prefix=prefix,
                token_hash=hash_token(raw_boot),
                expires_at=expires_at,
            )
        )
        self._record_event(
            connector,
            event_type="connector.registered",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            message=f"Registered {connector.connector_type} connector '{connector.name}'.",
            metadata={"allowed_namespaces": namespaces},
        )
        await self.session.commit()
        await self.session.refresh(connector)

        return ConnectorRegistrationResponse(
            connector=ConnectorOut.model_validate(connector),
            bootstrap_token=raw_boot,
            token_prefix=prefix,
            bootstrap_expires_at=expires_at,
        )

    async def get_detail(
        self, project_id: uuid.UUID, connector_id: uuid.UUID
    ) -> ConnectorDetailOut:
        await self._require_project(project_id)
        connector = await self.repo.get_by_id(project_id, connector_id)
        if connector is None:
            raise AppException(
                code="CONNECTOR_NOT_FOUND",
                message="Connector not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if await self._reconcile_timeout(connector):
            await self.session.commit()
            await self.session.refresh(connector)

        events = await self.repo.list_events(connector.id)
        active_token = await self.repo.get_latest_active_token(connector.id)
        return ConnectorDetailOut(
            connector=ConnectorOut.model_validate(connector),
            active_token_prefix=active_token.token_prefix if active_token else None,
            active_token_expires_at=active_token.expires_at if active_token else None,
            events=[ConnectorEventOut.model_validate(e) for e in events],
        )

    async def rotate_credentials(
        self,
        *,
        project_id: uuid.UUID,
        connector_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> ConnectorRegistrationResponse:
        await self._require_project(project_id)
        connector = await self.repo.get_by_id(project_id, connector_id)
        if connector is None:
            raise AppException(
                code="CONNECTOR_NOT_FOUND",
                message="Connector not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if connector.status == "revoked" or not connector.is_active:
            raise AppException(
                code="CONNECTOR_REVOKED",
                message="Cannot rotate credentials for a revoked or deactivated connector.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        now = datetime.now(timezone.utc)
        await self.repo.revoke_all_tokens(connector.id, now, actor_user_id)

        raw_boot, prefix = _generate_bootstrap_token()
        expires_at = now + timedelta(minutes=BOOTSTRAP_TTL_MINUTES)
        self.session.add(
            ConnectorToken(
                workspace_id=self.workspace_id,
                connector_id=connector.id,
                token_type="bootstrap",
                token_prefix=prefix,
                token_hash=hash_token(raw_boot),
                expires_at=expires_at,
            )
        )
        connector.status = "pending"
        self._record_event(
            connector,
            event_type="connector.rotated",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            message="Previous credentials revoked and new one-time bootstrap token issued.",
        )
        await self.session.commit()
        await self.session.refresh(connector)

        return ConnectorRegistrationResponse(
            connector=ConnectorOut.model_validate(connector),
            bootstrap_token=raw_boot,
            token_prefix=prefix,
            bootstrap_expires_at=expires_at,
        )

    async def revoke_connector(
        self,
        *,
        project_id: uuid.UUID,
        connector_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> ConnectorOut:
        await self._require_project(project_id)
        connector = await self.repo.get_by_id(project_id, connector_id)
        if connector is None:
            raise AppException(
                code="CONNECTOR_NOT_FOUND",
                message="Connector not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if connector.status == "revoked":
            return ConnectorOut.model_validate(connector)

        now = datetime.now(timezone.utc)
        await self.repo.revoke_all_tokens(connector.id, now, actor_user_id)
        connector.status = "revoked"
        connector.revoked_at = now
        self._record_event(
            connector,
            event_type="connector.revoked",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            message="Connector credentials immediately revoked.",
        )
        await self.session.commit()
        await self.session.refresh(connector)
        return ConnectorOut.model_validate(connector)

    async def deactivate_connector(
        self,
        *,
        project_id: uuid.UUID,
        connector_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> ConnectorOut:
        await self._require_project(project_id)
        connector = await self.repo.get_by_id(project_id, connector_id)
        if connector is None:
            raise AppException(
                code="CONNECTOR_NOT_FOUND",
                message="Connector not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        now = datetime.now(timezone.utc)
        await self.repo.revoke_all_tokens(connector.id, now, actor_user_id)
        connector.is_active = False
        if connector.status != "revoked":
            connector.status = "disconnected"
        self._record_event(
            connector,
            event_type="connector.deactivated",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            message="Connector deactivated and active tokens revoked.",
        )
        await self.session.commit()
        await self.session.refresh(connector)
        return ConnectorOut.model_validate(connector)

    async def delete_connector(self, project_id: uuid.UUID, connector_id: uuid.UUID) -> None:
        await self._require_project(project_id)
        connector = await self.repo.get_by_id(project_id, connector_id)
        if connector is None:
            raise AppException(
                code="CONNECTOR_NOT_FOUND",
                message="Connector not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        await self.session.delete(connector)
        await self.session.commit()


class ConnectorWireService:
    """Handles connector-authenticated enrollment and telemetry/heartbeat wire calls."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ConnectorWireRepository(session)

    async def enroll(
        self,
        payload: ConnectorEnrollRequest,
        *,
        client_ip: str | None = None,
        correlation_id: str | None = None,
    ) -> ConnectorEnrollResponse:
        token_rec = await self.repo.get_token_by_hash(hash_token(payload.bootstrap_token))
        if token_rec is None or token_rec.token_type != "bootstrap":
            raise AppException(
                code="INVALID_BOOTSTRAP_TOKEN",
                message="Bootstrap token is invalid.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        if token_rec.revoked_at is not None:
            raise AppException(
                code="BOOTSTRAP_TOKEN_REVOKED",
                message="Bootstrap token has been revoked.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        if token_rec.consumed_at is not None:
            raise AppException(
                code="BOOTSTRAP_TOKEN_ALREADY_USED",
                message="Bootstrap token has already been used for enrollment.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        now = datetime.now(timezone.utc)
        if token_rec.expires_at is not None and _ensure_utc(token_rec.expires_at) <= now:
            raise AppException(
                code="BOOTSTRAP_TOKEN_EXPIRED",
                message="Bootstrap token has expired.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

        connector = await self.repo.get_connector_by_id(token_rec.connector_id)
        if connector is None or not connector.is_active or connector.status == "revoked":
            raise AppException(
                code="CONNECTOR_REVOKED",
                message="Connector is revoked or deactivated.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        if not can_transition(connector.status, "enrolling") or not can_transition(
            "enrolling", "connected"
        ):
            raise AppException(
                code="INVALID_CONNECTOR_STATE",
                message=f"Cannot enroll connector from state '{connector.status}'.",
                status_code=status.HTTP_409_CONFLICT,
            )

        token_rec.consumed_at = now
        raw_access, prefix = _generate_access_token()
        access_expires = now + timedelta(days=ACCESS_TOKEN_TTL_DAYS)
        self.session.add(
            ConnectorToken(
                workspace_id=connector.workspace_id,
                connector_id=connector.id,
                token_type="access",
                token_prefix=prefix,
                token_hash=hash_token(raw_access),
                expires_at=access_expires,
            )
        )

        connector.status = "connected"
        connector.agent_version = payload.agent_version
        if payload.capabilities:
            connector.capabilities = payload.capabilities
        connector.last_heartbeat_at = now
        connector.last_ip = client_ip
        connector.last_error = None
        connector.last_error_at = None

        self.session.add(
            ConnectorEvent(
                workspace_id=connector.workspace_id,
                project_id=connector.project_id,
                connector_id=connector.id,
                event_type="connector.enrolled",
                actor_type="connector",
                actor_id=str(connector.id),
                correlation_id=correlation_id,
                message=f"Connector enrolled successfully (agent v{payload.agent_version}).",
                metadata_json={"ip": client_ip},
            )
        )
        await self.session.commit()

        return ConnectorEnrollResponse(
            connector_id=connector.id,
            workspace_id=connector.workspace_id,
            project_id=connector.project_id,
            access_token=raw_access,
            token_prefix=prefix,
            expires_at=access_expires,
        )

    async def process_heartbeat(
        self,
        connector: Connector,
        payload: ConnectorHeartbeatRequest,
        *,
        client_ip: str | None = None,
        correlation_id: str | None = None,
    ) -> ConnectorHeartbeatResponse:
        if payload.project_id is not None and payload.project_id != connector.project_id:
            self.session.add(
                ConnectorEvent(
                    workspace_id=connector.workspace_id,
                    project_id=connector.project_id,
                    connector_id=connector.id,
                    event_type="connector.scope_violation",
                    actor_type="connector",
                    actor_id=str(connector.id),
                    correlation_id=correlation_id,
                    message=(
                        f"Rejected heartbeat claiming unauthorized project {payload.project_id}."
                    ),
                    metadata_json={"claimed_project_id": str(payload.project_id)},
                )
            )
            await self.session.commit()
            raise AppException(
                code="CONNECTOR_PROJECT_SCOPE_DENIED",
                message="Connector is not authorized for the requested project.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        if not can_transition(connector.status, payload.status):
            raise AppException(
                code="INVALID_STATE_TRANSITION",
                message=(
                    f"Cannot transition connector from '{connector.status}' to '{payload.status}'."
                ),
                status_code=status.HTTP_409_CONFLICT,
            )

        now = datetime.now(timezone.utc)
        prev_status = connector.status
        connector.status = payload.status
        connector.last_heartbeat_at = now
        if client_ip:
            connector.last_ip = client_ip
        if payload.agent_version:
            connector.agent_version = payload.agent_version

        if payload.status == "error":
            connector.last_error = payload.error_message or "Connector reported an error state."
            connector.last_error_at = now
            self.session.add(
                ConnectorEvent(
                    workspace_id=connector.workspace_id,
                    project_id=connector.project_id,
                    connector_id=connector.id,
                    event_type="connector.error",
                    actor_type="connector",
                    actor_id=str(connector.id),
                    correlation_id=correlation_id,
                    message=connector.last_error,
                )
            )
        else:
            connector.last_error = None
            connector.last_error_at = None
            if prev_status != "connected":
                self.session.add(
                    ConnectorEvent(
                        workspace_id=connector.workspace_id,
                        project_id=connector.project_id,
                        connector_id=connector.id,
                        event_type="connector.connected",
                        actor_type="connector",
                        actor_id=str(connector.id),
                        correlation_id=correlation_id,
                        message="Connector heartbeat restored connection.",
                    )
                )

        await self.session.commit()
        return ConnectorHeartbeatResponse(
            connector_id=connector.id,
            status=connector.status,
            last_heartbeat_at=now,
            server_time=now,
        )

    async def process_inventory_report(
        self,
        connector: Connector,
        payload: ConnectorInventoryReportRequest,
        *,
        correlation_id: str | None = None,
    ) -> ConnectorInventoryReportResponse:
        if payload.connector_id != connector.id or payload.project_id != connector.project_id:
            self.session.add(
                ConnectorEvent(
                    workspace_id=connector.workspace_id,
                    project_id=connector.project_id,
                    connector_id=connector.id,
                    event_type="connector.scope_violation",
                    actor_type="connector",
                    actor_id=str(connector.id),
                    correlation_id=correlation_id,
                    message="Rejected inventory report with mismatched connector or project ID.",
                )
            )
            await self.session.commit()
            raise AppException(
                code="CONNECTOR_PROJECT_SCOPE_DENIED",
                message="Connector is not authorized for the reported project or connector ID.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        now = datetime.now(timezone.utc)
        summary_meta = {
            "source": payload.source,
            "discovery_status": payload.discovery_status,
            "namespace_count": len(payload.namespaces),
            "node_count": len(payload.nodes),
            "pod_count": len(payload.pods),
            "deployment_count": len(payload.deployments),
            "service_count": len(payload.services),
            "error_count": len(payload.errors),
        }
        event_type = (
            "connector.inventory_reported"
            if payload.discovery_status in {"collected", "partial"}
            else f"connector.inventory_{payload.discovery_status}"
        )
        msg = (
            payload.status_reason
            or f"Discovery '{payload.discovery_status}': {len(payload.pods)} pods, "
            f"{len(payload.deployments)} deployments, {len(payload.services)} services."
        )
        self.session.add(
            ConnectorEvent(
                workspace_id=connector.workspace_id,
                project_id=connector.project_id,
                connector_id=connector.id,
                event_type=event_type,
                actor_type="connector",
                actor_id=str(connector.id),
                correlation_id=correlation_id,
                message=msg[:500],
                metadata_json=summary_meta,
            )
        )
        await MonitoringService(self.session, connector.workspace_id).ingest_connector_inventory(
            connector, payload
        )
        await self.session.commit()
        return ConnectorInventoryReportResponse(
            accepted=True,
            connector_id=connector.id,
            project_id=connector.project_id,
            discovery_status=payload.discovery_status,
            received_at=now,
        )
