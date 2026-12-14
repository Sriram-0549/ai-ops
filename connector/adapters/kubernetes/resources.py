from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ClusterConnectionInfo(BaseModel):
    connected: bool
    api_server: str | None = None
    kubernetes_version: str | None = None
    platform: str | None = None


class NamespaceSummary(BaseModel):
    name: str
    phase: str


class NodeSummary(BaseModel):
    name: str
    ready: bool
    kubelet_version: str | None = None
    os_image: str | None = None
    capacity_cpu: str | None = None
    capacity_memory: str | None = None


class ContainerResourceSpec(BaseModel):
    name: str
    image: str | None = None
    ready: bool = False
    restart_count: int = 0
    cpu_request: str | None = None
    memory_request: str | None = None
    cpu_limit: str | None = None
    memory_limit: str | None = None


class PodSummary(BaseModel):
    name: str
    namespace: str
    phase: str
    ready: bool
    restart_count: int
    node_name: str | None = None
    containers: list[ContainerResourceSpec] = Field(default_factory=list)


class DeploymentSummary(BaseModel):
    name: str
    namespace: str
    desired_replicas: int
    ready_replicas: int
    available_replicas: int
    ready: bool


class ServiceSummary(BaseModel):
    name: str
    namespace: str
    service_type: str
    cluster_ip: str | None = None
    ports: list[str] = Field(default_factory=list)


class CollectionError(BaseModel):
    resource_kind: str
    namespace: str | None = None
    error_code: str
    message: str


class KubernetesDiscoveryReport(BaseModel):
    """Structured, source-tagged read-only Kubernetes discovery payload."""

    source: Literal["kubernetes"] = "kubernetes"
    connector_id: str
    project_id: str
    collected_at: datetime
    last_successful_collection_at: datetime | None = None
    discovery_status: Literal["collected", "partial", "unavailable", "error"]
    status_reason: str | None = None
    cluster_info: ClusterConnectionInfo | None = None
    namespaces: list[NamespaceSummary] = Field(default_factory=list)
    nodes: list[NodeSummary] = Field(default_factory=list)
    pods: list[PodSummary] = Field(default_factory=list)
    deployments: list[DeploymentSummary] = Field(default_factory=list)
    services: list[ServiceSummary] = Field(default_factory=list)
    errors: list[CollectionError] = Field(default_factory=list)


class K8sEventSummary(BaseModel):
    event_type: str = "Normal"
    reason: str
    message: str
    namespace: str = ""
    involved_kind: str = ""
    involved_name: str = ""
    source_component: str | None = None
    count: int = 1
    first_observed_at: datetime | None = None
    last_observed_at: datetime


class KubernetesEventBatch(BaseModel):
    """Structured read-only Kubernetes events batch."""

    source: Literal["kubernetes"] = "kubernetes"
    connector_id: str
    project_id: str
    collected_at: datetime
    discovery_status: Literal["collected", "partial", "unavailable", "error"]
    status_reason: str | None = None
    events: list[K8sEventSummary] = Field(default_factory=list)
    errors: list[CollectionError] = Field(default_factory=list)


class LogBatchItem(BaseModel):
    timestamp: datetime
    source: str = "kubernetes"
    severity: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    namespace: str = ""
    pod_name: str | None = None
    container_name: str | None = None
    resource_kind: str | None = None
    resource_name: str | None = None
    correlation_id: str | None = None
    message: str
    attributes: dict = Field(default_factory=dict)


class LogBatchPayload(BaseModel):
    connector_id: str
    project_id: str
    source: str = "kubernetes"
    collected_at: datetime
    logs: list[LogBatchItem] = Field(default_factory=list)
