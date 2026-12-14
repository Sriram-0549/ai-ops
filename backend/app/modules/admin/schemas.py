import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class WorkspaceConfigOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    workspace_id: uuid.UUID
    approval_ttl_minutes: int
    prevent_self_approval: bool
    incident_auto_create: bool
    incident_auto_resolve: bool
    notify_on_incident: bool
    notify_on_approval: bool
    audit_retention_days: int
    updated_by: uuid.UUID | None
    updated_at: datetime | None = None


class WorkspaceConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approval_ttl_minutes: int | None = Field(default=None, ge=5, le=10080)
    prevent_self_approval: bool | None = None
    incident_auto_create: bool | None = None
    incident_auto_resolve: bool | None = None
    notify_on_incident: bool | None = None
    notify_on_approval: bool | None = None
    audit_retention_days: int | None = Field(default=None, ge=7, le=3650)


class MemberStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["active", "suspended"]


class MemberStatusOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID
    status: str


class SystemHealthOut(BaseModel):
    environment: str
    database_connected: bool
    database_dialect: str
    redis_configured: bool
    ai_provider_configured: bool
    prometheus_configured: bool
    loki_configured: bool
    rate_limiting_enabled: bool
    default_approval_ttl_minutes: int
    prevent_self_approval: bool
