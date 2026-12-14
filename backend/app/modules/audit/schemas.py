import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AuditRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID | None
    category: str
    event_type: str
    actor_type: str
    actor_id: str | None
    target_type: str | None
    target_id: str | None
    outcome: str
    correlation_id: str | None
    summary: str
    metadata_json: dict
    created_at: datetime


class AuditListOut(BaseModel):
    items: list[AuditRecordOut]
    total: int
    limit: int
    offset: int


class AuditSummaryOut(BaseModel):
    total: int
    user_activity: int
    infrastructure_action: int
    security_event: int
    admin_config: int
    denied_or_failed: int
    audit_retention_days: int = 90
