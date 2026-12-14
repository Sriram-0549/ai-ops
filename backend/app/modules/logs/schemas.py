import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LogSeverity = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class LogItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: datetime
    source: str = Field(default="kubernetes", min_length=1, max_length=32)
    severity: LogSeverity = "INFO"
    namespace: str = Field(default="", max_length=63)
    pod_name: str | None = Field(default=None, max_length=253)
    container_name: str | None = Field(default=None, max_length=128)
    resource_kind: str | None = Field(default=None, max_length=32)
    resource_name: str | None = Field(default=None, max_length=253)
    correlation_id: str | None = Field(default=None, max_length=64)
    message: str = Field(min_length=1, max_length=16384)
    attributes: dict = Field(default_factory=dict)
    fingerprint: str | None = Field(default=None, max_length=64)


class LogBatchIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connector_id: uuid.UUID
    project_id: uuid.UUID
    source: str = Field(default="kubernetes", min_length=1, max_length=32)
    collected_at: datetime
    logs: list[LogItemIn] = Field(min_length=1, max_length=500)
    nonce: str | None = Field(default=None, min_length=8, max_length=128)


class LogBatchIngestResponse(BaseModel):
    accepted: bool
    ingested: int
    duplicates_skipped: int
    received_at: datetime


class K8sEventItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_type: str = Field(default="Normal", max_length=24)
    reason: str = Field(min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=16384)
    namespace: str = Field(default="", max_length=63)
    involved_kind: str = Field(default="", max_length=32)
    involved_name: str = Field(default="", max_length=253)
    source_component: str | None = Field(default=None, max_length=120)
    count: int = Field(default=1, ge=1, le=1000000)
    first_observed_at: datetime | None = None
    last_observed_at: datetime
    fingerprint: str | None = Field(default=None, max_length=64)


class EventBatchIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connector_id: uuid.UUID
    project_id: uuid.UUID
    source: str = Field(default="kubernetes", min_length=1, max_length=32)
    collected_at: datetime
    discovery_status: Literal["collected", "partial", "unavailable", "error"] = "collected"
    status_reason: str | None = Field(default=None, max_length=500)
    events: list[K8sEventItemIn] = Field(default_factory=list, max_length=500)
    errors: list[dict] = Field(default_factory=list, max_length=100)
    nonce: str | None = Field(default=None, min_length=8, max_length=128)


class EventBatchIngestResponse(BaseModel):
    accepted: bool
    ingested: int
    duplicates_skipped: int
    discovery_status: str
    received_at: datetime


class LogEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    connector_id: uuid.UUID
    timestamp: datetime
    ingested_at: datetime
    source: str
    severity: str
    namespace: str
    pod_name: str | None
    container_name: str | None
    resource_kind: str | None
    resource_name: str | None
    correlation_id: str | None
    message: str
    attributes_json: dict
    is_untrusted: bool


class PaginatedLogsOut(BaseModel):
    items: list[LogEntryOut]
    total: int
    limit: int
    offset: int


class KubernetesEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    connector_id: uuid.UUID
    event_type: str
    reason: str
    message: str
    namespace: str
    involved_kind: str
    involved_name: str
    source_component: str | None
    count: int
    first_observed_at: datetime | None
    last_observed_at: datetime
    ingested_at: datetime


class PaginatedEventsOut(BaseModel):
    items: list[KubernetesEventOut]
    total: int
    limit: int
    offset: int


class LogCollectionStatusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    connector_id: uuid.UUID
    source: str
    status: str
    status_reason: str | None
    logs_ingested: int
    events_ingested: int
    duplicates_skipped: int
    errors_json: list[dict]
    collected_at: datetime


class LogsStatusSummaryOut(BaseModel):
    project_id: uuid.UUID
    total_logs: int
    total_events: int
    loki_available: bool
    loki_status_reason: str | None
    latest_collection: LogCollectionStatusOut | None
    recent_collections: list[LogCollectionStatusOut]


class LokiQueryResponseOut(BaseModel):
    available: bool
    provider: str = "loki"
    status_reason: str | None = None
    entries: list[dict] = Field(default_factory=list)
