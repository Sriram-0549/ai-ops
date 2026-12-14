import uuid
from datetime import datetime, timezone

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.modules.admin.service import get_effective_workspace_config
from app.modules.ai_agent.repository import AIAgentTenantRepository
from app.modules.ai_agent.schemas import (
    AIInvestigationDetailOut,
    AIInvestigationOut,
    RemediationProposalOut,
    StartInvestigationRequest,
)
from app.modules.ai_agent.service import AIAgentService
from app.modules.audit.service import AuditService
from app.modules.incidents.models import (
    Incident,
    IncidentEvidenceRef,
    IncidentTimelineEvent,
)
from app.modules.incidents.repository import IncidentTenantRepository
from app.modules.incidents.schemas import (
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
    can_transition_incident,
)
from app.modules.logs.repository import LogsTenantRepository
from app.modules.logs.schemas import KubernetesEventOut, LogEntryOut
from app.modules.monitoring.repository import MonitoringTenantRepository
from app.modules.monitoring.schemas import AlertInstanceOut, InfrastructureResourceOut
from app.modules.notifications.service import NotificationService
from app.modules.projects.repository import ProjectTenantRepository
from app.modules.workspaces.models import WorkspaceMember


class IncidentService:
    """Orchestrates incident lifecycle, timeline, evidence correlation, and AI integration."""

    def __init__(
        self,
        session: AsyncSession,
        workspace_id: uuid.UUID,
        settings: Settings | None = None,
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.settings = settings or get_settings()
        self.repo = IncidentTenantRepository(session, workspace_id)
        self.projects = ProjectTenantRepository(session, workspace_id)
        self.monitoring_repo = MonitoringTenantRepository(session, workspace_id)
        self.logs_repo = LogsTenantRepository(session, workspace_id)
        self.ai_repo = AIAgentTenantRepository(session, workspace_id)

    async def _require_project(self, project_id: uuid.UUID):
        project = await self.projects.get_by_id(project_id)
        if project is None:
            raise AppException(
                code="PROJECT_NOT_FOUND",
                message="Project not found in this workspace.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return project

    async def _require_incident(self, project_id: uuid.UUID, incident_id: uuid.UUID) -> Incident:
        await self._require_project(project_id)
        inc = await self.repo.get_by_id(project_id, incident_id)
        if inc is None:
            raise AppException(
                code="INCIDENT_NOT_FOUND",
                message="Incident not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return inc

    async def _validate_workspace_member(self, user_id: uuid.UUID) -> None:
        member = (
            await self.session.execute(
                select(WorkspaceMember).where(
                    WorkspaceMember.workspace_id == self.workspace_id,
                    WorkspaceMember.user_id == user_id,
                    WorkspaceMember.status == "active",
                )
            )
        ).scalar_one_or_none()
        if member is None:
            raise AppException(
                code="ASSIGNEE_NOT_IN_WORKSPACE",
                message="Assigned user must be an active member of this workspace.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

    def _add_timeline(
        self,
        incident: Incident,
        *,
        event_type: str,
        actor_type: str,
        actor_id: str | None,
        summary: str,
        correlation_id: str | None = None,
        details: dict | None = None,
    ) -> None:
        self.session.add(
            IncidentTimelineEvent(
                workspace_id=self.workspace_id,
                incident_id=incident.id,
                event_type=event_type,
                actor_type=actor_type,
                actor_id=actor_id,
                correlation_id=correlation_id,
                summary=summary[:500],
                details_json=details or {},
            )
        )

    async def get_overview(self, project_id: uuid.UUID) -> IncidentOverviewOut:
        await self._require_project(project_id)
        counts = await self.repo.get_overview_counts(project_id)
        return IncidentOverviewOut(project_id=project_id, **counts)

    async def list_incidents(
        self,
        project_id: uuid.UUID,
        *,
        status_filter: str | None = None,
        severity: str | None = None,
        assigned_to: uuid.UUID | None = None,
        source: str | None = None,
        q: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> PaginatedIncidentsOut:
        await self._require_project(project_id)
        rows, total = await self.repo.list_incidents(
            project_id,
            status=status_filter,
            severity=severity,
            assigned_to=assigned_to,
            source=source,
            q=q,
            limit=limit,
            offset=offset,
        )
        return PaginatedIncidentsOut(
            items=[IncidentOut.from_orm_incident(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def create_manual_incident(
        self,
        *,
        project_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: IncidentCreateRequest,
        correlation_id: str | None = None,
    ) -> IncidentOut:
        await self._require_project(project_id)
        if payload.assigned_to is not None:
            await self._validate_workspace_member(payload.assigned_to)

        num = await self.repo.next_incident_number(project_id)
        inc = Incident(
            workspace_id=self.workspace_id,
            project_id=project_id,
            incident_number=num,
            title=payload.title.strip(),
            description=payload.description.strip(),
            severity=payload.severity,
            status="open",
            source="manual",
            assigned_to=payload.assigned_to,
            created_by=actor_user_id,
        )
        self.session.add(inc)
        await self.session.flush()
        self._add_timeline(
            inc,
            event_type="incident.created",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary=f"Manual incident INC-{num:04d} created ({payload.severity}).",
        )
        AuditService(self.session, self.workspace_id).add_record(
            category="user_activity",
            event_type="incident_created",
            actor_type="user",
            actor_id=str(actor_user_id),
            project_id=project_id,
            target_type="incident",
            target_id=str(inc.id),
            correlation_id=correlation_id,
            summary=f"Created incident INC-{num:04d}: {inc.title}",
        )
        ws_cfg = await get_effective_workspace_config(self.session, self.workspace_id)
        if ws_cfg is None or ws_cfg.notify_on_incident:
            NotificationService(self.session, self.workspace_id).add_notification(
                notification_type="incident",
                severity="critical" if payload.severity in ("critical", "high") else "warning",
                title=f"Incident INC-{num:04d} Opened",
                message=f"{inc.title} ({payload.severity})",
                project_id=project_id,
                source_type="incident",
                source_id=str(inc.id),
            )
        await self.session.commit()
        await self.session.refresh(inc)
        return IncidentOut.from_orm_incident(inc)

    async def get_incident(self, project_id: uuid.UUID, incident_id: uuid.UUID) -> IncidentOut:
        inc = await self._require_incident(project_id, incident_id)
        return IncidentOut.from_orm_incident(inc)

    async def update_incident(
        self,
        *,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: IncidentUpdateRequest,
        correlation_id: str | None = None,
    ) -> IncidentOut:
        inc = await self._require_incident(project_id, incident_id)
        if payload.title is not None:
            inc.title = payload.title.strip()
        if payload.description is not None:
            inc.description = payload.description.strip()
        if payload.severity is not None and payload.severity != inc.severity:
            prev_sev = inc.severity
            inc.severity = payload.severity
            self._add_timeline(
                inc,
                event_type="severity.changed",
                actor_type="user",
                actor_id=str(actor_user_id),
                correlation_id=correlation_id,
                summary=f"Severity changed from {prev_sev} to {payload.severity}.",
                details={"from": prev_sev, "to": payload.severity},
            )
        if payload.status is not None and payload.status != inc.status:
            if not can_transition_incident(inc.status, payload.status):
                raise AppException(
                    code="INVALID_STATE_TRANSITION",
                    message=(
                        f"Cannot transition incident from '{inc.status}' to '{payload.status}'."
                    ),
                    status_code=status.HTTP_409_CONFLICT,
                )
            prev_st = inc.status
            inc.status = payload.status
            self._add_timeline(
                inc,
                event_type="status.changed",
                actor_type="user",
                actor_id=str(actor_user_id),
                correlation_id=correlation_id,
                summary=f"Status changed from {prev_st} to {payload.status}.",
                details={"from": prev_st, "to": payload.status},
            )

        await self.session.commit()
        await self.session.refresh(inc)
        return IncidentOut.from_orm_incident(inc)

    async def acknowledge_incident(
        self,
        *,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        note: str | None = None,
        correlation_id: str | None = None,
    ) -> IncidentOut:
        inc = await self._require_incident(project_id, incident_id)
        if not can_transition_incident(inc.status, "acknowledged"):
            raise AppException(
                code="INVALID_STATE_TRANSITION",
                message=f"Cannot acknowledge incident from state '{inc.status}'.",
                status_code=status.HTTP_409_CONFLICT,
            )
        inc.status = "acknowledged"
        inc.acknowledged_at = datetime.now(timezone.utc)
        self._add_timeline(
            inc,
            event_type="status.changed",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary="Incident acknowledged.",
            details={"note": note} if note else {},
        )
        await self.session.commit()
        await self.session.refresh(inc)
        return IncidentOut.from_orm_incident(inc)

    async def assign_incident(
        self,
        *,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        assignee_id: uuid.UUID | None,
        correlation_id: str | None = None,
    ) -> IncidentOut:
        inc = await self._require_incident(project_id, incident_id)
        if assignee_id is not None:
            await self._validate_workspace_member(assignee_id)
        inc.assigned_to = assignee_id
        self._add_timeline(
            inc,
            event_type="user.assigned",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary=(
                f"Incident assigned to user {assignee_id}."
                if assignee_id
                else "Incident unassigned."
            ),
            details={"assigned_to": str(assignee_id) if assignee_id else None},
        )
        await self.session.commit()
        await self.session.refresh(inc)
        return IncidentOut.from_orm_incident(inc)

    async def resolve_incident(
        self,
        *,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: IncidentResolveRequest,
        correlation_id: str | None = None,
    ) -> IncidentOut:
        inc = await self._require_incident(project_id, incident_id)
        if not can_transition_incident(inc.status, "resolved"):
            raise AppException(
                code="INVALID_STATE_TRANSITION",
                message=f"Cannot resolve incident from state '{inc.status}'.",
                status_code=status.HTTP_409_CONFLICT,
            )
        inc.status = "resolved"
        inc.resolved_at = datetime.now(timezone.utc)
        inc.resolution_summary = payload.resolution_summary.strip()
        self._add_timeline(
            inc,
            event_type="incident.resolved",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary="Incident resolved.",
            details={"resolution_summary": inc.resolution_summary},
        )
        await self.session.commit()
        await self.session.refresh(inc)
        return IncidentOut.from_orm_incident(inc)

    async def close_incident(
        self,
        *,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        note: str | None = None,
        correlation_id: str | None = None,
    ) -> IncidentOut:
        inc = await self._require_incident(project_id, incident_id)
        if not can_transition_incident(inc.status, "closed"):
            raise AppException(
                code="INVALID_STATE_TRANSITION",
                message=f"Cannot close incident from state '{inc.status}'.",
                status_code=status.HTTP_409_CONFLICT,
            )
        inc.status = "closed"
        inc.closed_at = datetime.now(timezone.utc)
        self._add_timeline(
            inc,
            event_type="incident.closed",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary="Incident closed.",
            details={"note": note} if note else {},
        )
        await self.session.commit()
        await self.session.refresh(inc)
        return IncidentOut.from_orm_incident(inc)

    async def reopen_incident(
        self,
        *,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        note: str | None = None,
        correlation_id: str | None = None,
    ) -> IncidentOut:
        inc = await self._require_incident(project_id, incident_id)
        if not can_transition_incident(inc.status, "open"):
            raise AppException(
                code="INVALID_STATE_TRANSITION",
                message=f"Only resolved incidents can be reopened (current: '{inc.status}').",
                status_code=status.HTTP_409_CONFLICT,
            )
        inc.status = "open"
        inc.resolved_at = None
        self._add_timeline(
            inc,
            event_type="incident.reopened",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary="Incident reopened.",
            details={"note": note} if note else {},
        )
        await self.session.commit()
        await self.session.refresh(inc)
        return IncidentOut.from_orm_incident(inc)

    async def list_timeline(
        self, project_id: uuid.UUID, incident_id: uuid.UUID
    ) -> list[IncidentTimelineEventOut]:
        await self._require_incident(project_id, incident_id)
        rows = await self.repo.list_timeline(incident_id)
        return [IncidentTimelineEventOut.model_validate(r) for r in rows]

    async def _verify_evidence_belongs_to_project(
        self, project_id: uuid.UUID, evidence_type: str, reference_id: uuid.UUID
    ) -> None:
        exists = False
        if evidence_type == "alert":
            alerts = await self.monitoring_repo.list_alert_instances(project_id, limit=500)
            exists = any(a.id == reference_id for a in alerts)
        elif evidence_type == "resource":
            exists = (await self.monitoring_repo.get_resource(project_id, reference_id)) is not None
        elif evidence_type == "log":
            exists = (await self.logs_repo.get_log_by_id(project_id, reference_id)) is not None
        elif evidence_type == "k8s_event":
            events, _ = await self.logs_repo.search_events(project_id, limit=500)
            exists = any(e.id == reference_id for e in events)
        elif evidence_type == "investigation":
            exists = (
                await self.ai_repo.get_investigation(project_id, reference_id)
            ) is not None
        elif evidence_type == "proposal":
            exists = (await self.ai_repo.get_proposal(project_id, reference_id)) is not None

        if not exists:
            raise AppException(
                code="EVIDENCE_REFERENCE_NOT_FOUND",
                message=f"Referenced {evidence_type} does not exist in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

    async def link_evidence(
        self,
        *,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: IncidentLinkEvidenceRequest,
        correlation_id: str | None = None,
    ) -> IncidentEvidenceRefOut:
        inc = await self._require_incident(project_id, incident_id)
        await self._verify_evidence_belongs_to_project(
            project_id, payload.evidence_type, payload.reference_id
        )
        existing = await self.repo.get_evidence_ref(
            inc.id, payload.evidence_type, payload.reference_id
        )
        if existing is not None:
            return IncidentEvidenceRefOut.model_validate(existing)

        ref = IncidentEvidenceRef(
            workspace_id=self.workspace_id,
            project_id=project_id,
            incident_id=inc.id,
            evidence_type=payload.evidence_type,
            reference_id=payload.reference_id,
            note=payload.note.strip() if payload.note else None,
            added_by=actor_user_id,
        )
        self.session.add(ref)
        event_type = (
            "investigation.linked"
            if payload.evidence_type == "investigation"
            else "evidence.linked"
        )
        self._add_timeline(
            inc,
            event_type=event_type,
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary=f"Linked {payload.evidence_type} ({payload.reference_id}).",
            details={
                "evidence_type": payload.evidence_type,
                "reference_id": str(payload.reference_id),
            },
        )
        await self.session.commit()
        await self.session.refresh(ref)
        return IncidentEvidenceRefOut.model_validate(ref)

    async def get_evidence(
        self, project_id: uuid.UUID, incident_id: uuid.UUID
    ) -> IncidentEvidenceBundleOut:
        inc = await self._require_incident(project_id, incident_id)
        refs = await self.repo.list_evidence_refs(inc.id)
        by_type: dict[str, set[uuid.UUID]] = {}
        for r in refs:
            by_type.setdefault(r.evidence_type, set()).add(r.reference_id)

        alerts_out: list[dict] = []
        if "alert" in by_type:
            all_alerts = await self.monitoring_repo.list_alert_instances(project_id, limit=500)
            alerts_out = [
                AlertInstanceOut.model_validate(a).model_dump(mode="json")
                for a in all_alerts
                if a.id in by_type["alert"]
            ]

        resources_out: list[dict] = []
        for rid in by_type.get("resource", set()):
            res = await self.monitoring_repo.get_resource(project_id, rid)
            if res is not None:
                resources_out.append(
                    InfrastructureResourceOut.model_validate(res).model_dump(mode="json")
                )

        logs_out: list[dict] = []
        for lid in by_type.get("log", set()):
            log = await self.logs_repo.get_log_by_id(project_id, lid)
            if log is not None:
                logs_out.append(LogEntryOut.model_validate(log).model_dump(mode="json"))

        events_out: list[dict] = []
        if "k8s_event" in by_type:
            all_events, _ = await self.logs_repo.search_events(project_id, limit=500)
            events_out = [
                KubernetesEventOut.model_validate(e).model_dump(mode="json")
                for e in all_events
                if e.id in by_type["k8s_event"]
            ]

        inv_out: list[dict] = []
        for iid in by_type.get("investigation", set()):
            inv = await self.ai_repo.get_investigation(project_id, iid)
            if inv is not None:
                inv_out.append(AIInvestigationOut.model_validate(inv).model_dump(mode="json"))

        prop_out: list[dict] = []
        for pid in by_type.get("proposal", set()):
            prop = await self.ai_repo.get_proposal(project_id, pid)
            if prop is not None:
                prop_out.append(RemediationProposalOut.model_validate(prop).model_dump(mode="json"))

        return IncidentEvidenceBundleOut(
            incident_id=inc.id,
            references=[IncidentEvidenceRefOut.model_validate(r) for r in refs],
            alerts=alerts_out,
            resources=resources_out,
            logs=logs_out,
            k8s_events=events_out,
            investigations=inv_out,
            proposals=prop_out,
        )

    async def start_investigation_for_incident(
        self,
        *,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> AIInvestigationDetailOut:
        inc = await self._require_incident(project_id, incident_id)
        if inc.status in {"open", "acknowledged"}:
            inc.status = "investigating"
            self._add_timeline(
                inc,
                event_type="status.changed",
                actor_type="user",
                actor_id=str(actor_user_id),
                correlation_id=correlation_id,
                summary="Moved incident to investigating status for AI troubleshooting.",
            )
            await self.session.flush()

        ai_svc = AIAgentService(self.session, self.workspace_id, self.settings)
        inc_key = f"INC-{inc.incident_number:04d}"
        prompt = f"Investigate incident {inc_key}: {inc.title}. {inc.description}"
        detail = await ai_svc.start_investigation(
            project_id=project_id,
            actor_user_id=actor_user_id,
            payload=StartInvestigationRequest(user_request=prompt[:2000]),
        )

        # Link investigation back to the incident
        existing_ref = await self.repo.get_evidence_ref(
            inc.id, "investigation", detail.investigation.id
        )
        if existing_ref is None:
            self.session.add(
                IncidentEvidenceRef(
                    workspace_id=self.workspace_id,
                    project_id=project_id,
                    incident_id=inc.id,
                    evidence_type="investigation",
                    reference_id=detail.investigation.id,
                    note="AI investigation started from incident",
                    added_by=actor_user_id,
                )
            )
            self._add_timeline(
                inc,
                event_type="investigation.linked",
                actor_type="ai",
                actor_id=str(detail.investigation.id),
                correlation_id=correlation_id,
                summary=f"Linked AI investigation ({detail.investigation.status}).",
            )
            await self.session.commit()

        return detail
