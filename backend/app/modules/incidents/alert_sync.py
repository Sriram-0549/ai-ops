import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.admin.service import get_effective_workspace_config
from app.modules.incidents.models import (
    Incident,
    IncidentEvidenceRef,
    IncidentTimelineEvent,
)
from app.modules.incidents.repository import IncidentTenantRepository
from app.modules.notifications.service import NotificationService

ALERT_TO_INCIDENT_SEVERITY = {
    "critical": "critical",
    "high": "high",
    "warning": "medium",
    "info": "low",
}


class IncidentAlertSynchronizer:
    """Creates and resolves incidents automatically from verified monitoring alerts."""

    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.repo = IncidentTenantRepository(session, workspace_id)
        self.settings = get_settings()

    async def sync_firing_alert(
        self,
        *,
        project_id: uuid.UUID,
        alert_id: uuid.UUID,
        fingerprint: str,
        severity: str,
        summary: str,
        resource_id: uuid.UUID | None,
    ) -> Incident | None:
        ws_cfg = await get_effective_workspace_config(self.session, self.workspace_id)
        auto_create = (
            ws_cfg.incident_auto_create
            if ws_cfg is not None
            else self.settings.incidents_auto_create_from_alerts
        )
        if not auto_create:
            return None

        existing = await self.repo.get_active_by_alert_fingerprint(project_id, fingerprint)
        if existing is None:
            num = await self.repo.next_incident_number(project_id)
            inc = Incident(
                workspace_id=self.workspace_id,
                project_id=project_id,
                incident_number=num,
                title=summary[:200],
                description=f"Automatically opened from monitoring alert: {summary}",
                severity=ALERT_TO_INCIDENT_SEVERITY.get(severity, "medium"),
                status="open",
                source="alert",
                alert_fingerprint=fingerprint,
            )
            self.session.add(inc)
            await self.session.flush()
            self.session.add(
                IncidentTimelineEvent(
                    workspace_id=self.workspace_id,
                    incident_id=inc.id,
                    event_type="incident.created",
                    actor_type="system",
                    summary=f"Incident INC-{num:04d} created from alert.",
                    details_json={"alert_id": str(alert_id), "fingerprint": fingerprint},
                )
            )
            existing = inc
            if ws_cfg is None or ws_cfg.notify_on_incident:
                NotificationService(self.session, self.workspace_id).add_notification(
                    notification_type="incident",
                    severity="critical" if inc.severity in ("critical", "high") else "warning",
                    title=f"Alert Incident INC-{num:04d} Opened",
                    message=inc.title,
                    project_id=project_id,
                    source_type="incident",
                    source_id=str(inc.id),
                )

        # Link alert & resource if not already linked
        if await self.repo.get_evidence_ref(existing.id, "alert", alert_id) is None:
            self.session.add(
                IncidentEvidenceRef(
                    workspace_id=self.workspace_id,
                    project_id=project_id,
                    incident_id=existing.id,
                    evidence_type="alert",
                    reference_id=alert_id,
                    note="Originating firing alert",
                )
            )
            self.session.add(
                IncidentTimelineEvent(
                    workspace_id=self.workspace_id,
                    incident_id=existing.id,
                    event_type="alert.linked",
                    actor_type="system",
                    summary="Linked firing alert to incident.",
                    details_json={"alert_id": str(alert_id)},
                )
            )

        if (
            resource_id is not None
            and await self.repo.get_evidence_ref(existing.id, "resource", resource_id) is None
        ):
            self.session.add(
                IncidentEvidenceRef(
                    workspace_id=self.workspace_id,
                    project_id=project_id,
                    incident_id=existing.id,
                    evidence_type="resource",
                    reference_id=resource_id,
                    note="Affected infrastructure resource",
                )
            )

        return existing

    async def sync_resolved_alert(
        self,
        *,
        project_id: uuid.UUID,
        fingerprint: str,
    ) -> None:
        ws_cfg = await get_effective_workspace_config(self.session, self.workspace_id)
        auto_resolve = (
            ws_cfg.incident_auto_resolve
            if ws_cfg is not None
            else self.settings.incidents_auto_resolve_on_alert_clear
        )
        if not auto_resolve:
            return

        inc = await self.repo.get_active_by_alert_fingerprint(project_id, fingerprint)
        if inc is None or inc.source != "alert":
            return

        now = datetime.now(timezone.utc)
        inc.status = "resolved"
        inc.resolved_at = now
        inc.resolution_summary = "Underlying monitoring alert condition resolved."
        self.session.add(
            IncidentTimelineEvent(
                workspace_id=self.workspace_id,
                incident_id=inc.id,
                event_type="incident.resolved",
                actor_type="system",
                summary="Incident automatically resolved after alert cleared.",
                details_json={"fingerprint": fingerprint},
            )
        )
