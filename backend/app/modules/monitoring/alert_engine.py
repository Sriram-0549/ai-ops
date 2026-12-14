import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.incidents.alert_sync import IncidentAlertSynchronizer
from app.modules.monitoring.models import AlertInstance, AlertRule
from app.modules.monitoring.repository import MonitoringTenantRepository


class AlertEvaluator:
    """Rule-based alert evaluator with duplicate suppression and auto-resolution."""

    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.repo = MonitoringTenantRepository(session, workspace_id)

    async def evaluate_project(self, project_id: uuid.UUID) -> dict[str, int]:
        rules = [r for r in await self.repo.list_alert_rules(project_id) if r.is_enabled]
        if not rules:
            return {"evaluated_rules": 0, "fired": 0, "resolved": 0}

        resources = await self.repo.list_resources(project_id, include_deleted=False)
        collections = await self.repo.list_collection_records(project_id, limit=1)
        latest_collection = collections[0] if collections else None

        cpu_metrics = await self.repo.list_metrics(
            project_id, metric_name="cpu_utilization", limit=5
        )
        mem_metrics = await self.repo.list_metrics(
            project_id, metric_name="memory_utilization", limit=5
        )
        latest_cpu = cpu_metrics[-1] if cpu_metrics else None
        latest_mem = mem_metrics[-1] if mem_metrics else None

        firing_instances = await self.repo.list_alert_instances(
            project_id, status="firing", limit=500
        )
        firing_by_fp = {inst.fingerprint: inst for inst in firing_instances}

        active_fingerprints: set[str] = set()
        newly_fired: list[AlertInstance] = []
        fired_count = 0
        resolved_count = 0
        now = datetime.now(timezone.utc)

        def _trigger(
            *,
            rule: AlertRule,
            fingerprint: str,
            resource_id: uuid.UUID | None,
            summary: str,
            evidence: dict,
        ) -> None:
            nonlocal fired_count
            active_fingerprints.add(fingerprint)
            if fingerprint in firing_by_fp:
                return  # Suppress duplicate alert for ongoing condition
            inst = AlertInstance(
                workspace_id=self.workspace_id,
                project_id=project_id,
                rule_id=rule.id,
                resource_id=resource_id,
                fingerprint=fingerprint,
                severity=rule.severity,
                status="firing",
                condition_summary=summary[:500],
                evidence_json=evidence,
                created_at=now,
            )
            self.session.add(inst)
            firing_by_fp[fingerprint] = inst
            newly_fired.append(inst)
            fired_count += 1

        for rule in rules:
            cond = rule.condition_type
            ns_filter = rule.namespace

            if cond == "pod_not_ready":
                for r in resources:
                    if r.resource_kind == "pod" and (not ns_filter or r.namespace == ns_filter):
                        if r.is_ready is False:
                            fp = f"{rule.id}:pod:{r.namespace}:{r.name}"
                            _trigger(
                                rule=rule,
                                fingerprint=fp,
                                resource_id=r.id,
                                summary=f"Pod '{r.namespace}/{r.name}' is not ready.",
                                evidence={"status": r.status, "phase": r.details_json.get("phase")},
                            )

            elif cond == "deployment_unavailable":
                for r in resources:
                    if r.resource_kind == "deployment" and (
                        not ns_filter or r.namespace == ns_filter
                    ):
                        if r.is_ready is False:
                            fp = f"{rule.id}:deployment:{r.namespace}:{r.name}"
                            _trigger(
                                rule=rule,
                                fingerprint=fp,
                                resource_id=r.id,
                                summary=f"Deployment '{r.namespace}/{r.name}' is unavailable.",
                                evidence={
                                    "desired_replicas": r.details_json.get("desired_replicas"),
                                    "ready_replicas": r.details_json.get("ready_replicas"),
                                },
                            )

            elif cond == "node_not_ready":
                for r in resources:
                    if r.resource_kind == "node" and r.is_ready is False:
                        fp = f"{rule.id}:node::{r.name}"
                        _trigger(
                            rule=rule,
                            fingerprint=fp,
                            resource_id=r.id,
                            summary=f"Node '{r.name}' is NotReady.",
                            evidence={"status": r.status},
                        )

            elif cond == "excessive_pod_restarts":
                threshold = int(rule.threshold_value if rule.threshold_value is not None else 5)
                for r in resources:
                    if r.resource_kind == "pod" and (not ns_filter or r.namespace == ns_filter):
                        if r.restart_count >= threshold:
                            fp = f"{rule.id}:pod_restarts:{r.namespace}:{r.name}"
                            _trigger(
                                rule=rule,
                                fingerprint=fp,
                                resource_id=r.id,
                                summary=(
                                    f"Pod '{r.namespace}/{r.name}' has {r.restart_count} restarts "
                                    f"(threshold: {threshold})."
                                ),
                                evidence={"restart_count": r.restart_count, "threshold": threshold},
                            )

            elif cond == "high_cpu_utilization" and latest_cpu is not None:
                threshold = float(
                    rule.threshold_value if rule.threshold_value is not None else 85.0
                )
                if latest_cpu.value >= threshold:
                    fp = f"{rule.id}:cpu"
                    _trigger(
                        rule=rule,
                        fingerprint=fp,
                        resource_id=None,
                        summary=f"CPU utilization {latest_cpu.value:.1f}% >= {threshold:.1f}%.",
                        evidence={"value": latest_cpu.value, "threshold": threshold},
                    )

            elif cond == "high_memory_utilization" and latest_mem is not None:
                threshold = float(
                    rule.threshold_value if rule.threshold_value is not None else 85.0
                )
                if latest_mem.value >= threshold:
                    fp = f"{rule.id}:memory"
                    _trigger(
                        rule=rule,
                        fingerprint=fp,
                        resource_id=None,
                        summary=f"Memory utilization {latest_mem.value:.1f}% >= {threshold:.1f}%.",
                        evidence={"value": latest_mem.value, "threshold": threshold},
                    )

            elif cond == "collection_failure" and latest_collection is not None:
                if latest_collection.discovery_status == "error":
                    fp = f"{rule.id}:collection:{latest_collection.connector_id}"
                    _trigger(
                        rule=rule,
                        fingerprint=fp,
                        resource_id=None,
                        summary=(
                            f"Monitoring collection failed: "
                            f"{latest_collection.status_reason or 'unknown error'}"
                        ),
                        evidence={"discovery_status": latest_collection.discovery_status},
                    )

        inc_sync = IncidentAlertSynchronizer(self.session, self.workspace_id)
        if newly_fired:
            await self.session.flush()
            for inst in newly_fired:
                await inc_sync.sync_firing_alert(
                    project_id=project_id,
                    alert_id=inst.id,
                    fingerprint=inst.fingerprint,
                    severity=inst.severity,
                    summary=inst.condition_summary,
                    resource_id=inst.resource_id,
                )

        # Resolve alerts whose condition cleared
        enabled_rule_ids = {r.id for r in rules}
        for fp, inst in firing_by_fp.items():
            if inst.rule_id in enabled_rule_ids and fp not in active_fingerprints:
                inst.status = "resolved"
                inst.resolved_at = now
                resolved_count += 1
                await inc_sync.sync_resolved_alert(project_id=project_id, fingerprint=fp)

        return {
            "evaluated_rules": len(rules),
            "fired": fired_count,
            "resolved": resolved_count,
        }
