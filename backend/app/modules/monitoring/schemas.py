import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

RFC1123_LABEL_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")

AlertConditionType = Literal[
    "pod_not_ready",
    "deployment_unavailable",
    "node_not_ready",
    "excessive_pod_restarts",
    "high_cpu_utilization",
    "high_memory_utilization",
    "collection_failure",
]
AlertSeverity = Literal["info", "warning", "high", "critical"]


class InfrastructureResourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    connector_id: uuid.UUID
    runtime: str
    resource_kind: str
    namespace: str
    name: str
    status: str
    is_ready: bool | None
    is_deleted: bool
    restart_count: int
    details_json: dict
    collected_at: datetime
    last_successful_update_at: datetime | None
    deleted_at: datetime | None


class ResourceInventoryHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    resource_id: uuid.UUID
    previous_status: str | None
    new_status: str
    change_type: str
    summary: str
    recorded_at: datetime


class MonitoringMetricOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    metric_name: str
    resource_kind: str | None
    resource_name: str | None
    namespace: str
    value: float
    unit: str
    metric_timestamp: datetime


class ResourceDetailOut(BaseModel):
    resource: InfrastructureResourceOut
    history: list[ResourceInventoryHistoryOut]
    recent_metrics: list[MonitoringMetricOut]


class MonitoringCollectionRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    connector_id: uuid.UUID
    source: str
    discovery_status: str
    status_reason: str | None
    resource_counts_json: dict
    errors_json: list[dict]
    collected_at: datetime


class MetricPointOut(BaseModel):
    timestamp: datetime
    value: float
    unit: str
    resource_name: str | None = None
    namespace: str = ""
    source: str = "prometheus"


class PrometheusMetricsResponse(BaseModel):
    available: bool
    source: str = "prometheus"
    status_reason: str | None = None
    cpu_series: list[MetricPointOut] = Field(default_factory=list)
    memory_series: list[MetricPointOut] = Field(default_factory=list)
    latest_cpu_percent: float | None = None
    latest_memory_percent: float | None = None


class MonitoringOverviewOut(BaseModel):
    project_id: uuid.UUID
    health_status: Literal["healthy", "warning", "critical", "unavailable"]
    total_resources: int
    healthy_resources: int
    warning_resources: int
    critical_resources: int
    unavailable_resources: int
    deleted_resources: int
    node_count: int
    pod_count: int
    deployment_count: int
    service_count: int
    firing_alerts: int
    last_successful_collection_at: datetime | None
    latest_collection_status: str | None
    prometheus_available: bool


class AlertRuleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    condition_type: AlertConditionType
    threshold_value: float | None = Field(default=None, ge=0.0, le=100000.0)
    severity: AlertSeverity = "warning"
    namespace: str | None = Field(default=None, max_length=63)
    is_enabled: bool = True

    @field_validator("namespace")
    @classmethod
    def validate_ns(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip().lower()
        if not RFC1123_LABEL_RE.match(cleaned):
            raise ValueError("namespace must be a valid RFC 1123 DNS label.")
        return cleaned


class AlertRuleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    threshold_value: float | None = Field(default=None, ge=0.0, le=100000.0)
    severity: AlertSeverity | None = None
    namespace: str | None = Field(default=None, max_length=63)
    is_enabled: bool | None = None


class AlertRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    name: str
    condition_type: str
    threshold_value: float | None
    severity: str
    namespace: str | None
    is_enabled: bool
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class AlertInstanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    rule_id: uuid.UUID
    resource_id: uuid.UUID | None
    fingerprint: str
    severity: str
    status: str
    condition_summary: str
    evidence_json: dict
    created_at: datetime
    resolved_at: datetime | None
