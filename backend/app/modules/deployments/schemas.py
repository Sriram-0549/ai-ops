import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.approvals.schemas import ApprovalRequestOut


class ConnectorSummaryOut(BaseModel):
    id: uuid.UUID
    name: str
    connector_type: str
    status: str
    is_active: bool
    last_heartbeat_at: datetime | None = None
    last_error: str | None = None


class DeploymentWorkloadOut(BaseModel):
    id: uuid.UUID
    name: str
    namespace: str
    runtime: str
    status: str
    is_ready: bool | None
    image: str | None = None
    tag: str | None = None
    desired_replicas: int | None = None
    ready_replicas: int | None = None
    available_replicas: int | None = None
    revision: int | None = None
    strategy: str | None = None
    collected_at: datetime
    last_successful_update_at: datetime | None = None


class GovernedOperationHistoryOut(BaseModel):
    execution_job_id: uuid.UUID
    approval_request_id: uuid.UUID
    proposal_id: uuid.UUID
    action_name: str
    resource_type: str
    parameters: dict
    adapter_mode: str
    status: str
    verification_status: str
    result_summary: str | None = None
    error_message: str | None = None
    requested_by: uuid.UUID | None = None
    approved_by: uuid.UUID | None = None
    executed_by: uuid.UUID | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class DeploymentsOverviewOut(BaseModel):
    project_id: uuid.UUID
    connection_state: str
    connection_reason: str
    provider: str
    connector: ConnectorSummaryOut | None = None
    supported_actions: list[str]
    workloads: list[DeploymentWorkloadOut]
    history: list[GovernedOperationHistoryOut]
    pending_approvals: list[ApprovalRequestOut]


class DeployVersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    namespace: str = Field(min_length=1, max_length=63)
    deployment: str = Field(min_length=1, max_length=63)
    image: str = Field(min_length=1, max_length=255)
    tag: str = Field(min_length=1, max_length=128)
    rationale: str = Field(
        default="Deploy updated application version via Nexus AI governance",
        min_length=4,
        max_length=1000,
    )


class RollbackDeploymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    namespace: str = Field(min_length=1, max_length=63)
    deployment: str = Field(min_length=1, max_length=63)
    revision: int | None = Field(default=None, ge=1, le=10000)
    rationale: str = Field(
        default="Roll back deployment to previous known-good revision",
        min_length=4,
        max_length=1000,
    )


class GovernedOperationSubmitOut(BaseModel):
    approval_request: ApprovalRequestOut
    governance_note: str
