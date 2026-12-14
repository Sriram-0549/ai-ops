import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.modules.connectors.models import Connector, ConnectorEvent
from app.modules.logs.loki_client import LokiClient
from app.modules.logs.models import KubernetesEventRecord, LogCollectionStatus, LogEntry
from app.modules.logs.repository import LogsTenantRepository
from app.modules.logs.sanitizer import (
    compute_event_fingerprint,
    compute_log_fingerprint,
    sanitize_attributes,
    sanitize_untrusted_text,
)
from app.modules.logs.schemas import (
    EventBatchIngestRequest,
    EventBatchIngestResponse,
    KubernetesEventOut,
    LogBatchIngestRequest,
    LogBatchIngestResponse,
    LogCollectionStatusOut,
    LogEntryOut,
    LogsStatusSummaryOut,
    LokiQueryResponseOut,
    PaginatedEventsOut,
    PaginatedLogsOut,
)
from app.modules.projects.repository import ProjectTenantRepository


class LogsService:
    """Orchestrates untrusted log/event ingestion, deduplication, search, and retention."""

    def __init__(
        self,
        session: AsyncSession,
        workspace_id: uuid.UUID,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.settings = settings or get_settings()
        self.repo = LogsTenantRepository(session, workspace_id)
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

    async def ingest_log_batch(
        self,
        connector: Connector,
        payload: LogBatchIngestRequest,
        *,
        correlation_id: str | None = None,
    ) -> LogBatchIngestResponse:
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
                    message="Rejected log batch with mismatched connector or project ID.",
                )
            )
            await self.session.commit()
            raise AppException(
                code="CONNECTOR_PROJECT_SCOPE_DENIED",
                message="Connector is not authorized for the reported project or connector ID.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        prepared: list[tuple[str, LogEntry]] = []
        seen_in_batch: set[str] = set()
        for item in payload.logs:
            sanitized_msg = sanitize_untrusted_text(item.message)
            fp = item.fingerprint or compute_log_fingerprint(
                timestamp_iso=item.timestamp.isoformat(),
                source=item.source,
                namespace=item.namespace,
                pod_name=item.pod_name,
                message=sanitized_msg,
            )
            if fp in seen_in_batch:
                continue
            seen_in_batch.add(fp)
            prepared.append(
                (
                    fp,
                    LogEntry(
                        workspace_id=connector.workspace_id,
                        project_id=connector.project_id,
                        connector_id=connector.id,
                        fingerprint=fp,
                        timestamp=item.timestamp,
                        source=item.source,
                        severity=item.severity,
                        namespace=item.namespace.strip().lower(),
                        pod_name=item.pod_name,
                        container_name=item.container_name,
                        resource_kind=item.resource_kind,
                        resource_name=item.resource_name,
                        correlation_id=item.correlation_id or correlation_id,
                        message=sanitized_msg,
                        attributes_json=sanitize_attributes(item.attributes),
                        is_untrusted=True,
                    ),
                )
            )

        existing_fps = await self.repo.get_existing_log_fingerprints(
            connector.project_id, [fp for fp, _ in prepared]
        )
        ingested = 0
        for fp, entry in prepared:
            if fp not in existing_fps:
                self.session.add(entry)
                ingested += 1
        duplicates_skipped = len(payload.logs) - ingested

        self.session.add(
            LogCollectionStatus(
                workspace_id=connector.workspace_id,
                project_id=connector.project_id,
                connector_id=connector.id,
                source=payload.source,
                status="collected",
                logs_ingested=ingested,
                events_ingested=0,
                duplicates_skipped=duplicates_skipped,
                collected_at=payload.collected_at,
            )
        )
        await self.session.commit()
        return LogBatchIngestResponse(
            accepted=True,
            ingested=ingested,
            duplicates_skipped=duplicates_skipped,
            received_at=datetime.now(timezone.utc),
        )

    async def ingest_event_batch(
        self,
        connector: Connector,
        payload: EventBatchIngestRequest,
        *,
        correlation_id: str | None = None,
    ) -> EventBatchIngestResponse:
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
                    message="Rejected event batch with mismatched connector or project ID.",
                )
            )
            await self.session.commit()
            raise AppException(
                code="CONNECTOR_PROJECT_SCOPE_DENIED",
                message="Connector is not authorized for the reported project or connector ID.",
                status_code=status.HTTP_403_FORBIDDEN,
            )

        prepared: list[tuple[str, KubernetesEventRecord]] = []
        seen_in_batch: set[str] = set()
        for item in payload.events:
            fp = item.fingerprint or compute_event_fingerprint(
                namespace=item.namespace,
                involved_kind=item.involved_kind,
                involved_name=item.involved_name,
                reason=item.reason,
                last_observed_iso=item.last_observed_at.isoformat(),
            )
            if fp in seen_in_batch:
                continue
            seen_in_batch.add(fp)
            prepared.append(
                (
                    fp,
                    KubernetesEventRecord(
                        workspace_id=connector.workspace_id,
                        project_id=connector.project_id,
                        connector_id=connector.id,
                        fingerprint=fp,
                        event_type=item.event_type,
                        reason=item.reason,
                        message=sanitize_untrusted_text(item.message),
                        namespace=item.namespace.strip().lower(),
                        involved_kind=item.involved_kind,
                        involved_name=item.involved_name,
                        source_component=item.source_component,
                        count=item.count,
                        first_observed_at=item.first_observed_at,
                        last_observed_at=item.last_observed_at,
                    ),
                )
            )

        existing_fps = await self.repo.get_existing_event_fingerprints(
            connector.project_id, [fp for fp, _ in prepared]
        )
        ingested = 0
        for fp, ev in prepared:
            if fp not in existing_fps:
                self.session.add(ev)
                ingested += 1
        duplicates_skipped = len(payload.events) - ingested

        self.session.add(
            LogCollectionStatus(
                workspace_id=connector.workspace_id,
                project_id=connector.project_id,
                connector_id=connector.id,
                source=payload.source,
                status=payload.discovery_status,
                status_reason=payload.status_reason,
                logs_ingested=0,
                events_ingested=ingested,
                duplicates_skipped=duplicates_skipped,
                errors_json=payload.errors,
                collected_at=payload.collected_at,
            )
        )
        await self.session.commit()
        return EventBatchIngestResponse(
            accepted=True,
            ingested=ingested,
            duplicates_skipped=duplicates_skipped,
            discovery_status=payload.discovery_status,
            received_at=datetime.now(timezone.utc),
        )

    async def search_logs(
        self,
        project_id: uuid.UUID,
        *,
        severity: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        namespace: str | None = None,
        pod: str | None = None,
        container: str | None = None,
        source: str | None = None,
        correlation_id: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedLogsOut:
        await self._require_project(project_id)
        rows, total = await self.repo.search_logs(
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
        return PaginatedLogsOut(
            items=[LogEntryOut.model_validate(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_log_detail(self, project_id: uuid.UUID, log_id: uuid.UUID) -> LogEntryOut:
        await self._require_project(project_id)
        row = await self.repo.get_log_by_id(project_id, log_id)
        if row is None:
            raise AppException(
                code="LOG_ENTRY_NOT_FOUND",
                message="Log entry not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return LogEntryOut.model_validate(row)

    async def search_events(
        self,
        project_id: uuid.UUID,
        *,
        event_type: str | None = None,
        reason: str | None = None,
        namespace: str | None = None,
        resource_name: str | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedEventsOut:
        await self._require_project(project_id)
        rows, total = await self.repo.search_events(
            project_id,
            event_type=event_type,
            reason=reason,
            namespace=namespace,
            resource_name=resource_name,
            q=q,
            limit=limit,
            offset=offset,
        )
        return PaginatedEventsOut(
            items=[KubernetesEventOut.model_validate(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_status_summary(self, project_id: uuid.UUID) -> LogsStatusSummaryOut:
        await self._require_project(project_id)
        total_logs, total_events = await self.repo.get_status_counts(project_id)
        collections = await self.repo.list_collection_statuses(project_id)
        loki_configured = bool(self.settings.loki_url.strip())
        return LogsStatusSummaryOut(
            project_id=project_id,
            total_logs=total_logs,
            total_events=total_events,
            loki_available=loki_configured,
            loki_status_reason=(
                None if loki_configured else "Loki endpoint is not configured."
            ),
            latest_collection=(
                LogCollectionStatusOut.model_validate(collections[0]) if collections else None
            ),
            recent_collections=[LogCollectionStatusOut.model_validate(c) for c in collections],
        )

    async def query_loki(
        self,
        project_id: uuid.UUID,
        *,
        namespace: str | None = None,
        lookback_minutes: int = 60,
        limit: int = 100,
        loki_client: LokiClient | None = None,
    ) -> LokiQueryResponseOut:
        await self._require_project(project_id)
        if namespace:
            connectors = (
                await self.session.execute(
                    select(Connector).where(
                        Connector.workspace_id == self.workspace_id,
                        Connector.project_id == project_id,
                        Connector.is_active.is_(True),
                        Connector.status != "revoked",
                    )
                )
            ).scalars().all()
            allowed_ns = {
                ns for c in connectors for ns in (c.allowed_namespaces or []) if ns
            }
            if allowed_ns and namespace.strip() not in allowed_ns:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Requested namespace is outside this project's authorized scope.",
                )

        client = loki_client or LokiClient(
            base_url=self.settings.loki_url,
            bearer_token=self.settings.loki_bearer_token,
            timeout_seconds=self.settings.loki_timeout_seconds,
        )
        res = await client.query_logs(
            namespace=namespace, lookback_minutes=lookback_minutes, limit=limit
        )
        return LokiQueryResponseOut(
            available=res.available,
            provider=res.provider,
            status_reason=res.status_reason,
            entries=[
                {
                    "timestamp": e.timestamp.isoformat(),
                    "message": e.message,
                    "labels": e.labels,
                }
                for e in res.entries
            ],
        )

    async def enforce_retention(
        self, project_id: uuid.UUID, retention_days: int | None = None
    ) -> dict[str, int]:
        project = await self._require_project(project_id)
        days = retention_days or int(
            (project.settings_json or {}).get(
                "log_retention_days", self.settings.logs_retention_days
            )
        )
        cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, days))
        counts = await self.repo.prune_before(project_id, cutoff)
        await self.session.commit()
        return counts
