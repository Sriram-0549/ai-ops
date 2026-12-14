import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

RFC1123_LABEL_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")

ConnectorType = Literal["kubernetes", "docker", "hybrid"]
ConnectorStatus = Literal[
    "pending",
    "enrolling",
    "connected",
    "disconnected",
    "revoked",
    "error",
]

VALID_CONNECTOR_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"enrolling", "connected", "revoked", "error"},
    "enrolling": {"connected", "revoked", "error"},
    "connected": {"connected", "disconnected", "error", "revoked"},
    "disconnected": {"connected", "error", "revoked"},
    "error": {"connected", "disconnected", "revoked"},
    "revoked": set(),
}


def can_transition(current_status: str, target_status: str) -> bool:
    return target_status in VALID_CONNECTOR_TRANSITIONS.get(current_status, set())


class ConnectorCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    connector_type: ConnectorType = "kubernetes"
    allowed_namespaces: list[str] = Field(default_factory=list, max_length=20)
    capabilities: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("allowed_namespaces")
    @classmethod
    def validate_namespaces(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in values:
            ns = raw.strip().lower()
            if not ns:
                continue
            if len(ns) > 63 or not RFC1123_LABEL_RE.match(ns):
                raise ValueError(
                    f"Invalid namespace '{raw}': must be a valid RFC 1123 DNS label."
                )
            if ns not in cleaned:
                cleaned.append(ns)
        return cleaned


class ConnectorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    name: str
    connector_type: str
    allowed_namespaces: list[str]
    capabilities: list[str]
    status: str
    is_active: bool
    agent_version: str | None
    last_heartbeat_at: datetime | None
    last_ip: str | None
    last_error: str | None
    last_error_at: datetime | None
    revoked_at: datetime | None
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class ConnectorRegistrationResponse(BaseModel):
    connector: ConnectorOut
    bootstrap_token: str
    token_prefix: str
    bootstrap_expires_at: datetime


class ConnectorEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    event_type: str
    actor_type: str
    actor_id: str | None
    correlation_id: str | None
    message: str
    metadata_json: dict
    created_at: datetime


class ConnectorDetailOut(BaseModel):
    connector: ConnectorOut
    active_token_prefix: str | None
    active_token_expires_at: datetime | None
    events: list[ConnectorEventOut]


class ConnectorEnrollRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bootstrap_token: str = Field(min_length=16, max_length=512)
    agent_version: str = Field(default="0.1.0", min_length=1, max_length=40)
    capabilities: list[str] = Field(default_factory=list, max_length=20)


class ConnectorEnrollResponse(BaseModel):
    connector_id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    access_token: str
    token_prefix: str
    expires_at: datetime
    heartbeat_interval_seconds: int = 15
    ws_path: str = "/api/v1/connectors/ws"


class ConnectorHeartbeatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: uuid.UUID | None = None
    agent_version: str | None = Field(default=None, max_length=40)
    status: Literal["connected", "error"] = "connected"
    error_message: str | None = Field(default=None, max_length=500)
    nonce: str | None = Field(default=None, min_length=8, max_length=128)
    timestamp: datetime | None = None


class ConnectorHeartbeatResponse(BaseModel):
    connector_id: uuid.UUID
    status: str
    last_heartbeat_at: datetime
    server_time: datetime


class ConnectorInventoryReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["kubernetes", "docker", "hybrid"] = "kubernetes"
    connector_id: uuid.UUID
    project_id: uuid.UUID
    collected_at: datetime
    last_successful_collection_at: datetime | None = None
    discovery_status: Literal["collected", "partial", "unavailable", "error"]
    status_reason: str | None = Field(default=None, max_length=500)
    cluster_info: dict | None = None
    namespaces: list[dict] = Field(default_factory=list, max_length=50)
    nodes: list[dict] = Field(default_factory=list, max_length=200)
    pods: list[dict] = Field(default_factory=list, max_length=1000)
    deployments: list[dict] = Field(default_factory=list, max_length=500)
    services: list[dict] = Field(default_factory=list, max_length=500)
    errors: list[dict] = Field(default_factory=list, max_length=200)
    nonce: str | None = Field(default=None, min_length=8, max_length=128)


class ConnectorInventoryReportResponse(BaseModel):
    accepted: bool
    connector_id: uuid.UUID
    project_id: uuid.UUID
    discovery_status: str
    received_at: datetime


class ConnectorPendingExecutionOut(BaseModel):
    job_id: uuid.UUID
    project_id: uuid.UUID
    approval_request_id: uuid.UUID
    action_name: str
    resource_type: str
    parameters: dict
    allowed_namespaces: list[str]
    snapshot_sha256: str


class ConnectorPendingExecutionsResponse(BaseModel):
    connector_id: uuid.UUID
    project_id: uuid.UUID
    jobs: list[ConnectorPendingExecutionOut]


class ConnectorExecutionResultRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    completed: bool
    verified: bool = False
    output_summary: str = Field(default="", max_length=2000)
    error: str | None = Field(default=None, max_length=2000)
    verification_summary: str = Field(default="", max_length=2000)
    verification_details: dict = Field(default_factory=dict)


class ConnectorExecutionResultResponse(BaseModel):
    job_id: uuid.UUID
    status: str
    verification_status: str

