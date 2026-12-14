import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

IncidentSeverity = Literal["critical", "high", "medium", "low"]
IncidentStatus = Literal["open", "acknowledged", "investigating", "resolved", "closed"]
IncidentSource = Literal["alert", "manual", "ai_investigation"]
EvidenceType = Literal["alert", "resource", "log", "k8s_event", "investigation", "proposal"]

VALID_INCIDENT_TRANSITIONS: dict[str, set[str]] = {
    "open": {"acknowledged", "investigating", "resolved", "closed"},
    "acknowledged": {"investigating", "resolved", "closed"},
    "investigating": {"resolved", "closed"},
    "resolved": {"closed", "open"},
    "closed": set(),
}


def can_transition_incident(current_status: str, target_status: str) -> bool:
    return target_status in VALID_INCIDENT_TRANSITIONS.get(current_status, set())


class IncidentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=5000)
    severity: IncidentSeverity = "medium"
    assigned_to: uuid.UUID | None = None


class IncidentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    severity: IncidentSeverity | None = None
    status: Literal["investigating"] | None = None


class IncidentAssignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assigned_to: uuid.UUID | None = None


class IncidentResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolution_summary: str = Field(min_length=3, max_length=4000)


class IncidentActionNoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)


class IncidentLinkEvidenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_type: EvidenceType
    reference_id: uuid.UUID
    note: str | None = Field(default=None, max_length=500)


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    incident_number: int
    incident_key: str
    title: str
    description: str
    severity: str
    status: str
    source: str
    alert_fingerprint: str | None
    assigned_to: uuid.UUID | None
    created_by: uuid.UUID | None
    resolution_summary: str | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_incident(cls, inc) -> "IncidentOut":
        return cls(
            id=inc.id,
            workspace_id=inc.workspace_id,
            project_id=inc.project_id,
            incident_number=inc.incident_number,
            incident_key=f"INC-{inc.incident_number:04d}",
            title=inc.title,
            description=inc.description,
            severity=inc.severity,
            status=inc.status,
            source=inc.source,
            alert_fingerprint=inc.alert_fingerprint,
            assigned_to=inc.assigned_to,
            created_by=inc.created_by,
            resolution_summary=inc.resolution_summary,
            acknowledged_at=inc.acknowledged_at,
            resolved_at=inc.resolved_at,
            closed_at=inc.closed_at,
            created_at=inc.created_at,
            updated_at=inc.updated_at,
        )


class PaginatedIncidentsOut(BaseModel):
    items: list[IncidentOut]
    total: int
    limit: int
    offset: int


class IncidentOverviewOut(BaseModel):
    project_id: uuid.UUID
    total: int
    open_count: int
    acknowledged_count: int
    investigating_count: int
    resolved_count: int
    closed_count: int
    critical_open: int


class IncidentTimelineEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_id: uuid.UUID
    event_type: str
    actor_type: str
    actor_id: str | None
    correlation_id: str | None
    summary: str
    details_json: dict
    created_at: datetime


class IncidentEvidenceRefOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    evidence_type: str
    reference_id: uuid.UUID
    note: str | None
    added_by: uuid.UUID | None
    created_at: datetime


class IncidentEvidenceBundleOut(BaseModel):
    incident_id: uuid.UUID
    references: list[IncidentEvidenceRefOut]
    alerts: list[dict]
    resources: list[dict]
    logs: list[dict]
    k8s_events: list[dict]
    investigations: list[dict]
    proposals: list[dict]
