import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ConfidenceLevel = Literal["low", "medium", "high", "insufficient"]
AllowedProposedAction = Literal[
    "k8s.rollout_restart",
    "k8s.scale_deployment",
    "k8s.rollback_deployment",
    "docker.restart_container",
    "manual.config_review",
    "manual.resource_adjustment",
]


class DraftRemediationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    problem_summary: str = Field(min_length=3, max_length=500)
    affected_resource: dict = Field(default_factory=dict)
    proposed_action: AllowedProposedAction
    parameters: dict = Field(default_factory=dict)
    rationale: str = Field(min_length=3, max_length=2000)
    expected_result: str = Field(min_length=3, max_length=500)
    potential_risks: str = Field(min_length=3, max_length=500)
    required_permission: str = Field(default="deployments.operate", max_length=80)


class RootCauseItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=2, max_length=200)
    description: str = Field(min_length=3, max_length=2000)
    evidence_refs: list[str] = Field(default_factory=list, max_length=20)


class StructuredDiagnosisOutput(BaseModel):
    """Strict structured output expected from the AI provider."""

    model_config = ConfigDict(extra="forbid")

    incident_summary: str = Field(min_length=3, max_length=2000)
    affected_resources: list[dict] = Field(default_factory=list, max_length=30)
    observations: list[str] = Field(default_factory=list, max_length=30)
    probable_root_causes: list[RootCauseItem] = Field(default_factory=list, max_length=10)
    hypotheses: list[str] = Field(default_factory=list, max_length=20)
    missing_evidence: list[str] = Field(default_factory=list, max_length=20)
    confidence_level: ConfidenceLevel = "insufficient"
    confidence_explanation: str = Field(min_length=3, max_length=1000)
    recommended_next_steps: list[str] = Field(default_factory=list, max_length=20)
    proposed_remediations: list[DraftRemediationItem] = Field(default_factory=list, max_length=5)


class AIProviderStatusOut(BaseModel):
    configured: bool
    available: bool
    provider: str | None = None
    model: str | None = None
    status_reason: str | None = None


class StartInvestigationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_request: str = Field(min_length=5, max_length=2000)


class InvestigationToolCallOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tool_name: str
    sanitized_args_json: dict
    status: str
    record_count: int
    evidence_summary: str
    duration_ms: int
    created_at: datetime


class InvestigationFindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    finding_type: str
    title: str
    description: str
    evidence_refs_json: list[str]
    created_at: datetime


class AIInvestigationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    triggered_by: uuid.UUID
    user_request: str
    classification: str
    status: str
    provider_name: str | None
    model_name: str | None
    incident_summary: str | None
    affected_resources_json: list[dict]
    observations_json: list[str]
    hypotheses_json: list[str]
    missing_evidence_json: list[str]
    confidence_level: str | None
    confidence_explanation: str | None
    recommended_next_steps_json: list[str]
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class AIInvestigationDetailOut(BaseModel):
    investigation: AIInvestigationOut
    findings: list[InvestigationFindingOut]
    tool_calls: list[InvestigationToolCallOut]


class PaginatedInvestigationsOut(BaseModel):
    items: list[AIInvestigationOut]
    total: int
    limit: int
    offset: int


class CreateProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    investigation_id: uuid.UUID | None = None
    problem_summary: str = Field(min_length=3, max_length=500)
    affected_resource: dict = Field(default_factory=dict)
    proposed_action: AllowedProposedAction
    parameters: dict = Field(default_factory=dict)
    rationale: str = Field(min_length=3, max_length=2000)
    expected_result: str = Field(min_length=3, max_length=500)
    potential_risks: str = Field(min_length=3, max_length=500)
    required_permission: str = Field(default="deployments.operate", max_length=80)


class ProposalDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: str | None = Field(default=None, max_length=500)


class RemediationProposalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    investigation_id: uuid.UUID | None
    created_by: uuid.UUID
    problem_summary: str
    affected_resource_json: dict
    proposed_action: str
    parameters_json: dict
    rationale: str
    expected_result: str
    potential_risks: str
    required_permission: str
    approval_status: str
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    decision_comment: str | None
    created_at: datetime
    updated_at: datetime


class ProposalAuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    proposal_id: uuid.UUID
    actor_id: uuid.UUID
    action: str
    comment: str | None
    created_at: datetime


class PaginatedProposalsOut(BaseModel):
    items: list[RemediationProposalOut]
    total: int
    limit: int
    offset: int
