import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.approvals.schemas import ApprovalRequestOut
from app.modules.deployments.schemas import ConnectorSummaryOut, GovernedOperationHistoryOut


class OperationalWorkloadOut(BaseModel):
    id: uuid.UUID
    name: str
    namespace: str
    resource_kind: str
    runtime: str
    status: str
    is_ready: bool | None
    current_replicas: int | None = None
    desired_replicas: int | None = None
    ready_replicas: int | None = None
    restart_count: int = 0
    collected_at: datetime
    last_successful_update_at: datetime | None = None


class OperationsOverviewOut(BaseModel):
    project_id: uuid.UUID
    connection_state: str
    connection_reason: str
    provider: str
    connector: ConnectorSummaryOut | None = None
    supported_actions: list[str]
    workloads: list[OperationalWorkloadOut]
    history: list[GovernedOperationHistoryOut]
    pending_approvals: list[ApprovalRequestOut]


class ScaleWorkloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    namespace: str = Field(min_length=1, max_length=63)
    deployment: str = Field(min_length=1, max_length=63)
    replicas: int = Field(ge=0, le=50)
    rationale: str = Field(
        default="Adjust workload replica count via Nexus AI governance",
        min_length=4,
        max_length=1000,
    )


class RestartWorkloadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_kind: Literal["Deployment", "Container"] = "Deployment"
    namespace: str = Field(default="default", min_length=1, max_length=63)
    name: str = Field(min_length=1, max_length=128)
    rationale: str = Field(
        default="Restart workload via Nexus AI governance",
        min_length=4,
        max_length=1000,
    )
