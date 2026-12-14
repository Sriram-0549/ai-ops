import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ApprovalStatus = Literal["pending", "approved", "rejected", "expired", "cancelled"]
DecisionChoice = Literal["approve", "reject"]


class ApprovalRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal_id: uuid.UUID
    incident_id: uuid.UUID | None = None
    request_reason: str = Field(default="", max_length=500)
    expires_in_minutes: int | None = Field(default=None, ge=1, le=10080)


class ApprovalDecisionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: str | None = Field(default=None, max_length=500)


class ApprovalCancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class ApprovalDecisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    approval_request_id: uuid.UUID
    decided_by: uuid.UUID
    decision: str
    comment: str | None
    audit_metadata_json: dict
    decided_at: datetime


class ApprovalHistoryEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    approval_request_id: uuid.UUID
    event_type: str
    actor_type: str
    actor_id: str | None
    correlation_id: str | None
    summary: str
    metadata_json: dict
    created_at: datetime


class ApprovalSnapshotOut(BaseModel):
    approval_request_id: uuid.UUID
    snapshot_sha256: str
    hash_verified: bool
    verification_error: str | None = None
    snapshot: dict


class ApprovalRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    proposal_id: uuid.UUID
    incident_id: uuid.UUID | None
    requested_by: uuid.UUID
    status: str
    request_reason: str
    proposal_snapshot_json: dict
    snapshot_sha256: str
    hash_verified: bool = True
    is_expired: bool = False
    expires_at: datetime
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime
    decisions: list[ApprovalDecisionOut] = Field(default_factory=list)


class ApprovalListOut(BaseModel):
    items: list[ApprovalRequestOut]
    total: int
    limit: int
    offset: int


class ApprovalOverviewOut(BaseModel):
    total: int
    pending: int
    approved: int
    rejected: int
    expired: int
    cancelled: int
