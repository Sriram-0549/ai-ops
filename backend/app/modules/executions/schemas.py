import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ExecutionStatus = Literal[
    "pending",
    "validating",
    "authorized",
    "queued",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    "timed_out",
    "verification_failed",
]


class ExecutionTriggerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval_request_id: uuid.UUID
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)


class ExecutionCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class ActionSpecOut(BaseModel):
    action_id: str
    description: str
    resource_type: str
    required_permission: str
    risk_level: str
    expected_outcome: str
    verification_procedure: str
    timeout_seconds: int


class ExecutionAuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    execution_job_id: uuid.UUID
    event_type: str
    actor_type: str
    actor_id: str | None
    correlation_id: str | None
    summary: str
    metadata_json: dict
    created_at: datetime


class ExecutionJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    approval_request_id: uuid.UUID
    decision_id: uuid.UUID
    proposal_id: uuid.UUID
    incident_id: uuid.UUID | None
    initiated_by: uuid.UUID
    idempotency_key: str
    action_name: str
    resource_type: str
    validated_parameters_json: dict
    snapshot_sha256: str
    adapter_mode: str
    status: str
    result_summary: str | None
    verification_status: str
    verification_details_json: dict
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ExecutionListOut(BaseModel):
    items: list[ExecutionJobOut]
    total: int
    limit: int
    offset: int


class ExecutionOverviewOut(BaseModel):
    total: int
    pending: int
    running: int
    succeeded: int
    failed: int
    verification_failed: int
    timed_out: int
    cancelled: int
