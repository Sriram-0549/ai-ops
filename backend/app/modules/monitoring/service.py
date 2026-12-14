import uuid
from datetime import datetime, timedelta, timezone

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.modules.connectors.models import Connector
from app.modules.connectors.schemas import ConnectorInventoryReportRequest
from app.modules.monitoring.alert_engine import AlertEvaluator
from app.modules.monitoring.models import (
    AlertRule,
    InfrastructureResource,
    MonitoringCollectionRecord,
    MonitoringMetric,
    ResourceInventoryHistory,
)
from app.modules.monitoring.prometheus_client import PrometheusClient
from app.modules.monitoring.repository import MonitoringTenantRepository
from app.modules.monitoring.schemas import (
    AlertInstanceOut,
    AlertRuleCreateRequest,
    AlertRuleOut,
    AlertRuleUpdateRequest,
    InfrastructureResourceOut,
    MetricPointOut,
    MonitoringCollectionRecordOut,
    MonitoringMetricOut,
    MonitoringOverviewOut,
    PrometheusMetricsResponse,
    ResourceDetailOut,
    ResourceInventoryHistoryOut,
)
from app.modules.projects.repository import ProjectTenantRepository


def _compute_pod_status(item: dict) -> tuple[str, bool | None, int]:
    phase = str(item.get("phase") or "Unknown")
    ready = bool(item.get("ready", False))
    restarts = int(item.get("restart_count", 0) or 0)
    if phase in {"Failed", "Unknown"} or (phase == "Running" and not ready):
        return "critical", ready, restarts
    if restarts >= 5 or phase == "Pending":
        return "warning", ready, restarts
    return "healthy", ready, restarts


def _compute_deployment_status(item: dict) -> tuple[str, bool | None]:
    desired = int(item.get("desired_replicas", 0) or 0)
    ready_rep = int(item.get("ready_replicas", 0) or 0)
    ready = bool(item.get("ready", desired > 0 and ready_rep >= desired))
    if desired > 0 and ready_rep == 0:
        return "critical", False
    if not ready:
        return "warning", False
    return "healthy", True


class MonitoringService:
    """Orchestrates inventory sync, health calculation, Prometheus metrics, and alerts."""

    def __init__(
        self,
        session: AsyncSession,
        workspace_id: uuid.UUID,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.settings = settings or get_settings()
        self.repo = MonitoringTenantRepository(session, workspace_id)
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

    async def ingest_connector_inventory(
        self,
        connector: Connector,
        payload: ConnectorInventoryReportRequest,
    ) -> None:
        """Persist collection record, upsert discovered resources, and evaluate alert rules."""
        counts = {
            "namespaces": len(payload.namespaces),
            "nodes": len(payload.nodes),
            "pods": len(payload.pods),
            "deployments": len(payload.deployments),
            "services": len(payload.services),
        }
        record = MonitoringCollectionRecord(
            workspace_id=connector.workspace_id,
            project_id=connector.project_id,
            connector_id=connector.id,
            source=payload.source,
            discovery_status=payload.discovery_status,
            status_reason=payload.status_reason,
            resource_counts_json=counts,
            errors_json=payload.errors,
            collected_at=payload.collected_at,
        )
        self.session.add(record)

        if payload.discovery_status in {"collected", "partial"}:
            await self._sync_resources(connector, payload)

        await AlertEvaluator(self.session, self.workspace_id).evaluate_project(
            connector.project_id
        )

    async def _sync_resources(
        self,
        connector: Connector,
        payload: ConnectorInventoryReportRequest,
    ) -> None:
        existing_list = await self.repo.list_connector_active_resources(
            connector.project_id, connector.id
        )
        existing_by_key = {
            (r.resource_kind, r.namespace, r.name): r for r in existing_list
        }
        seen_keys: set[tuple[str, str, str]] = set()
        now = payload.collected_at

        async def _upsert(
            *,
            kind: str,
            namespace: str,
            name: str,
            res_status: str,
            is_ready: bool | None,
            restart_count: int,
            details: dict,
        ) -> None:
            key = (kind, namespace, name)
            seen_keys.add(key)
            existing = existing_by_key.get(key)
            if existing is None:
                res = InfrastructureResource(
                    workspace_id=connector.workspace_id,
                    project_id=connector.project_id,
                    connector_id=connector.id,
                    runtime=payload.source,
                    resource_kind=kind,
                    namespace=namespace,
                    name=name,
                    status=res_status,
                    is_ready=is_ready,
                    is_deleted=False,
                    restart_count=restart_count,
                    details_json=details,
                    collected_at=now,
                    last_successful_update_at=now,
                )
                self.session.add(res)
                await self.session.flush()
                self.session.add(
                    ResourceInventoryHistory(
                        workspace_id=connector.workspace_id,
                        project_id=connector.project_id,
                        resource_id=res.id,
                        previous_status=None,
                        new_status=res_status,
                        change_type="discovered",
                        summary=f"Discovered {kind} '{name}' ({res_status}).",
                        snapshot_json=details,
                        recorded_at=now,
                    )
                )
            else:
                prev_status = existing.status
                was_deleted = existing.is_deleted
                existing.status = res_status
                existing.is_ready = is_ready
                existing.is_deleted = False
                existing.deleted_at = None
                existing.restart_count = restart_count
                existing.details_json = details
                existing.collected_at = now
                existing.last_successful_update_at = now

                if was_deleted:
                    self.session.add(
                        ResourceInventoryHistory(
                            workspace_id=connector.workspace_id,
                            project_id=connector.project_id,
                            resource_id=existing.id,
                            previous_status=prev_status,
                            new_status=res_status,
                            change_type="restored",
                            summary=f"Restored {kind} '{name}' ({res_status}).",
                            snapshot_json=details,
                            recorded_at=now,
                        )
                    )
                elif prev_status != res_status:
                    self.session.add(
                        ResourceInventoryHistory(
                            workspace_id=connector.workspace_id,
                            project_id=connector.project_id,
                            resource_id=existing.id,
                            previous_status=prev_status,
                            new_status=res_status,
                            change_type="status_changed",
                            summary=f"{kind} '{name}' changed from {prev_status} to {res_status}.",
                            snapshot_json=details,
                            recorded_at=now,
                        )
                    )

        if payload.cluster_info:
            connected = bool(payload.cluster_info.get("connected", False))
            await _upsert(
                kind="cluster",
                namespace="",
                name=connector.name,
                res_status="healthy" if connected else "unavailable",
                is_ready=connected,
                restart_count=0,
                details=payload.cluster_info,
            )

        for node in payload.nodes:
            ready = bool(node.get("ready", False))
            await _upsert(
                kind="node",
                namespace="",
                name=str(node.get("name", "unknown")),
                res_status="healthy" if ready else "critical",
                is_ready=ready,
                restart_count=0,
                details=node,
            )

        for ns in payload.namespaces:
            phase = str(ns.get("phase", "Active"))
            await _upsert(
                kind="namespace",
                namespace=str(ns.get("name", "default")),
                name=str(ns.get("name", "default")),
                res_status="healthy" if phase == "Active" else "warning",
                is_ready=phase == "Active",
                restart_count=0,
                details=ns,
            )

        for pod in payload.pods:
            st, ready, restarts = _compute_pod_status(pod)
            await _upsert(
                kind="pod",
                namespace=str(pod.get("namespace", "default")),
                name=str(pod.get("name", "unknown")),
                res_status=st,
                is_ready=ready,
                restart_count=restarts,
                details=pod,
            )

        for dep in payload.deployments:
            st, ready = _compute_deployment_status(dep)
            await _upsert(
                kind="deployment",
                namespace=str(dep.get("namespace", "default")),
                name=str(dep.get("name", "unknown")),
                res_status=st,
                is_ready=ready,
                restart_count=0,
                details=dep,
            )

        for svc in payload.services:
            await _upsert(
                kind="service",
                namespace=str(svc.get("namespace", "default")),
                name=str(svc.get("name", "unknown")),
                res_status="healthy",
                is_ready=True,
                restart_count=0,
                details=svc,
            )

        # Only mark missing resources deleted on a full, clean collection
        if payload.discovery_status == "collected":
            for key, res in existing_by_key.items():
                if key not in seen_keys and not res.is_deleted:
                    prev = res.status
                    res.is_deleted = True
                    res.status = "deleted"
                    res.deleted_at = now
                    self.session.add(
                        ResourceInventoryHistory(
                            workspace_id=connector.workspace_id,
                            project_id=connector.project_id,
                            resource_id=res.id,
                            previous_status=prev,
                            new_status="deleted",
                            change_type="deleted",
                            summary=f"{res.resource_kind} '{res.name}' no longer reported.",
                            snapshot_json=res.details_json,
                            recorded_at=now,
                        )
                    )

    async def get_overview(self, project_id: uuid.UUID) -> MonitoringOverviewOut:
        await self._require_project(project_id)
        all_res = await self.repo.list_resources(project_id, include_deleted=True)
        active = [r for r in all_res if not r.is_deleted]
        deleted_count = len(all_res) - len(active)

        healthy = sum(1 for r in active if r.status == "healthy")
        warning = sum(1 for r in active if r.status == "warning")
        critical = sum(1 for r in active if r.status == "critical")
        unavailable = sum(1 for r in active if r.status == "unavailable")

        collections = await self.repo.list_collection_records(project_id, limit=20)
        latest = collections[0] if collections else None
        last_success = next(
            (c.collected_at for c in collections if c.discovery_status in {"collected", "partial"}),
            None,
        )
        firing = await self.repo.list_alert_instances(project_id, status="firing")

        if not active and (latest is None or latest.discovery_status in {"unavailable", "error"}):
            overall = "unavailable"
        elif critical > 0:
            overall = "critical"
        elif warning > 0 or unavailable > 0 or len(firing) > 0:
            overall = "warning"
        else:
            overall = "healthy"

        return MonitoringOverviewOut(
            project_id=project_id,
            health_status=overall,
            total_resources=len(active),
            healthy_resources=healthy,
            warning_resources=warning,
            critical_resources=critical,
            unavailable_resources=unavailable,
            deleted_resources=deleted_count,
            node_count=sum(1 for r in active if r.resource_kind == "node"),
            pod_count=sum(1 for r in active if r.resource_kind == "pod"),
            deployment_count=sum(1 for r in active if r.resource_kind == "deployment"),
            service_count=sum(1 for r in active if r.resource_kind == "service"),
            firing_alerts=len(firing),
            last_successful_collection_at=last_success,
            latest_collection_status=latest.discovery_status if latest else None,
            prometheus_available=bool(self.settings.prometheus_url.strip()),
        )

    async def list_resources(
        self,
        project_id: uuid.UUID,
        *,
        resource_kind: str | None = None,
        namespace: str | None = None,
        status_filter: str | None = None,
        include_deleted: bool = False,
    ) -> list[InfrastructureResourceOut]:
        await self._require_project(project_id)
        rows = await self.repo.list_resources(
            project_id,
            resource_kind=resource_kind,
            namespace=namespace,
            status=status_filter,
            include_deleted=include_deleted,
        )
        return [InfrastructureResourceOut.model_validate(r) for r in rows]

    async def get_resource_detail(
        self, project_id: uuid.UUID, resource_id: uuid.UUID
    ) -> ResourceDetailOut:
        await self._require_project(project_id)
        res = await self.repo.get_resource(project_id, resource_id)
        if res is None:
            raise AppException(
                code="RESOURCE_NOT_FOUND",
                message="Infrastructure resource not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        history = await self.repo.list_resource_history(project_id, resource_id=res.id, limit=50)
        metrics = await self.repo.list_metrics(project_id, resource_name=res.name, limit=100)
        return ResourceDetailOut(
            resource=InfrastructureResourceOut.model_validate(res),
            history=[ResourceInventoryHistoryOut.model_validate(h) for h in history],
            recent_metrics=[MonitoringMetricOut.model_validate(m) for m in metrics],
        )

    async def list_history(
        self, project_id: uuid.UUID, limit: int = 100
    ) -> list[ResourceInventoryHistoryOut]:
        await self._require_project(project_id)
        rows = await self.repo.list_resource_history(project_id, limit=limit)
        return [ResourceInventoryHistoryOut.model_validate(h) for h in rows]

    async def list_collection_records(
        self, project_id: uuid.UUID
    ) -> list[MonitoringCollectionRecordOut]:
        await self._require_project(project_id)
        rows = await self.repo.list_collection_records(project_id)
        return [MonitoringCollectionRecordOut.model_validate(c) for c in rows]

    async def get_metrics(
        self,
        project_id: uuid.UUID,
        *,
        lookback_minutes: int = 60,
        prometheus_client: PrometheusClient | None = None,
    ) -> PrometheusMetricsResponse:
        await self._require_project(project_id)
        prom = prometheus_client or PrometheusClient(
            base_url=self.settings.prometheus_url,
            connect_timeout=self.settings.prometheus_connect_timeout_seconds,
            query_timeout=self.settings.prometheus_query_timeout_seconds,
        )
        if not prom.is_configured:
            return PrometheusMetricsResponse(
                available=False,
                status_reason="Prometheus endpoint is not configured.",
            )

        cpu_res = await prom.query_range(
            template_name="cpu_utilization", lookback_minutes=lookback_minutes
        )
        mem_res = await prom.query_range(
            template_name="memory_utilization", lookback_minutes=lookback_minutes
        )
        if not cpu_res.available and not mem_res.available:
            return PrometheusMetricsResponse(
                available=False,
                status_reason=cpu_res.status_reason or mem_res.status_reason,
            )

        # Persist bounded real samples & enforce retention
        for sample in (cpu_res.samples or []) + (mem_res.samples or []):
            self.session.add(
                MonitoringMetric(
                    workspace_id=self.workspace_id,
                    project_id=project_id,
                    source="prometheus",
                    metric_name=sample.metric_name,
                    resource_kind=sample.resource_kind,
                    resource_name=sample.resource_name,
                    namespace=sample.namespace,
                    value=sample.value,
                    unit="percent",
                    labels_json=sample.labels or {},
                    metric_timestamp=sample.timestamp,
                )
            )
        cutoff = datetime.now(timezone.utc) - timedelta(
            days=self.settings.monitoring_metric_retention_days
        )
        await self.repo.prune_metrics_before(project_id, cutoff)
        await self.session.commit()

        cpu_points = [
            MetricPointOut(
                timestamp=s.timestamp,
                value=s.value,
                unit="percent",
                resource_name=s.resource_name,
                namespace=s.namespace,
                source="prometheus",
            )
            for s in (cpu_res.samples or [])
        ]
        mem_points = [
            MetricPointOut(
                timestamp=s.timestamp,
                value=s.value,
                unit="percent",
                resource_name=s.resource_name,
                namespace=s.namespace,
                source="prometheus",
            )
            for s in (mem_res.samples or [])
        ]
        return PrometheusMetricsResponse(
            available=True,
            source="prometheus",
            cpu_series=cpu_points,
            memory_series=mem_points,
            latest_cpu_percent=cpu_points[-1].value if cpu_points else None,
            latest_memory_percent=mem_points[-1].value if mem_points else None,
        )

    async def list_alert_rules(self, project_id: uuid.UUID) -> list[AlertRuleOut]:
        await self._require_project(project_id)
        rows = await self.repo.list_alert_rules(project_id)
        return [AlertRuleOut.model_validate(r) for r in rows]

    async def create_alert_rule(
        self,
        project_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: AlertRuleCreateRequest,
    ) -> AlertRuleOut:
        await self._require_project(project_id)
        rule = AlertRule(
            workspace_id=self.workspace_id,
            project_id=project_id,
            name=payload.name.strip(),
            condition_type=payload.condition_type,
            threshold_value=payload.threshold_value,
            severity=payload.severity,
            namespace=payload.namespace,
            is_enabled=payload.is_enabled,
            created_by=actor_user_id,
        )
        self.session.add(rule)
        await self.session.commit()
        await self.session.refresh(rule)
        return AlertRuleOut.model_validate(rule)

    async def update_alert_rule(
        self,
        project_id: uuid.UUID,
        rule_id: uuid.UUID,
        payload: AlertRuleUpdateRequest,
    ) -> AlertRuleOut:
        await self._require_project(project_id)
        rule = await self.repo.get_alert_rule(project_id, rule_id)
        if rule is None:
            raise AppException(
                code="ALERT_RULE_NOT_FOUND",
                message="Alert rule not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if payload.name is not None:
            rule.name = payload.name.strip()
        if "threshold_value" in payload.model_fields_set:
            rule.threshold_value = payload.threshold_value
        if payload.severity is not None:
            rule.severity = payload.severity
        if "namespace" in payload.model_fields_set:
            rule.namespace = payload.namespace
        if payload.is_enabled is not None:
            rule.is_enabled = payload.is_enabled
        await self.session.commit()
        await self.session.refresh(rule)
        return AlertRuleOut.model_validate(rule)

    async def delete_alert_rule(self, project_id: uuid.UUID, rule_id: uuid.UUID) -> None:
        await self._require_project(project_id)
        rule = await self.repo.get_alert_rule(project_id, rule_id)
        if rule is None:
            raise AppException(
                code="ALERT_RULE_NOT_FOUND",
                message="Alert rule not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        await self.session.delete(rule)
        await self.session.commit()

    async def list_alert_instances(
        self, project_id: uuid.UUID, *, status_filter: str | None = None
    ) -> list[AlertInstanceOut]:
        await self._require_project(project_id)
        rows = await self.repo.list_alert_instances(project_id, status=status_filter)
        return [AlertInstanceOut.model_validate(a) for a in rows]

    async def evaluate_alerts(self, project_id: uuid.UUID) -> dict[str, int]:
        await self._require_project(project_id)
        result = await AlertEvaluator(self.session, self.workspace_id).evaluate_project(project_id)
        await self.session.commit()
        return result
