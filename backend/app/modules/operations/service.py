import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.deployments.connection_context import (
    create_governed_operation_request,
    list_governed_operation_history,
    list_pending_operation_approvals,
    list_project_workloads,
    require_ready_connection,
    resolve_project_connection,
)
from app.modules.deployments.schemas import (
    ConnectorSummaryOut,
    GovernedOperationHistoryOut,
    GovernedOperationSubmitOut,
)
from app.modules.monitoring.models import InfrastructureResource
from app.modules.operations.schemas import (
    OperationalWorkloadOut,
    OperationsOverviewOut,
    RestartWorkloadRequest,
    ScaleWorkloadRequest,
)

OPERATION_ACTIONS = (
    "k8s.scale_deployment",
    "k8s.rollout_restart",
    "docker.restart_container",
)


def _to_operational_workload(res: InfrastructureResource) -> OperationalWorkloadOut:
    d = res.details_json or {}
    desired = d.get("replicas") if isinstance(d.get("replicas"), int) else None
    ready = d.get("ready_replicas") if isinstance(d.get("ready_replicas"), int) else None
    avail = d.get("available_replicas")
    current = (
        d.get("current_replicas")
        if isinstance(d.get("current_replicas"), int)
        else (avail if isinstance(avail, int) else ready)
    )
    return OperationalWorkloadOut(
        id=res.id,
        name=res.name,
        namespace=res.namespace,
        resource_kind=res.resource_kind,
        runtime=res.runtime,
        status=res.status,
        is_ready=res.is_ready,
        current_replicas=current,
        desired_replicas=desired,
        ready_replicas=ready,
        restart_count=res.restart_count,
        collected_at=res.collected_at,
        last_successful_update_at=res.last_successful_update_at,
    )


class OperationsService:
    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def get_overview(self, project_id: uuid.UUID) -> OperationsOverviewOut:
        ctx = await resolve_project_connection(self.session, self.workspace_id, project_id)
        workloads_raw = await list_project_workloads(
            self.session,
            self.workspace_id,
            project_id,
            ("deployment", "Deployment", "container", "Container"),
        )
        history_raw = await list_governed_operation_history(
            self.session, self.workspace_id, project_id, OPERATION_ACTIONS
        )
        pending = await list_pending_operation_approvals(
            self.session, self.workspace_id, project_id, OPERATION_ACTIONS
        )

        connector_out = (
            ConnectorSummaryOut(
                id=ctx.active_connector.id,
                name=ctx.active_connector.name,
                connector_type=ctx.active_connector.connector_type,
                status=ctx.active_connector.status,
                is_active=ctx.active_connector.is_active,
                last_heartbeat_at=ctx.active_connector.last_heartbeat_at,
                last_error=ctx.active_connector.last_error,
            )
            if ctx.active_connector
            else None
        )

        return OperationsOverviewOut(
            project_id=project_id,
            connection_state=ctx.state,
            connection_reason=ctx.reason,
            provider=ctx.provider,
            connector=connector_out,
            supported_actions=[a for a in ctx.supported_actions if a in OPERATION_ACTIONS],
            workloads=[_to_operational_workload(w) for w in workloads_raw],
            history=[GovernedOperationHistoryOut(**h) for h in history_raw],
            pending_approvals=pending,
        )

    async def propose_scale(
        self,
        *,
        project_id: uuid.UUID,
        payload: ScaleWorkloadRequest,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> GovernedOperationSubmitOut:
        ctx = await resolve_project_connection(self.session, self.workspace_id, project_id)
        require_ready_connection(ctx, "k8s.scale_deployment")

        approval = await create_governed_operation_request(
            self.session,
            workspace_id=self.workspace_id,
            project_id=project_id,
            actor_user_id=actor_user_id,
            action_name="k8s.scale_deployment",
            parameters={
                "namespace": payload.namespace,
                "deployment": payload.deployment,
                "replicas": payload.replicas,
            },
            affected_resource={
                "kind": "Deployment",
                "namespace": payload.namespace,
                "name": payload.deployment,
            },
            problem_summary=(
                f"Scale {payload.namespace}/{payload.deployment} to {payload.replicas} replicas"
            ),
            rationale=payload.rationale,
            expected_result=(
                f"Deployment '{payload.deployment}' scales to {payload.replicas} ready replicas."
            ),
            potential_risks=(
                "Scaling down reduces capacity; scaling up increases cluster resource usage."
            ),
            request_reason=f"Scale to {payload.replicas} replicas: {payload.rationale}",
            audit_category="operations",
            audit_event_type="operations.scale_requested",
            correlation_id=correlation_id,
        )
        return GovernedOperationSubmitOut(
            approval_request=approval,
            governance_note=(
                "Scaling proposal submitted for human approval. "
                "No replica change occurs until approved and executed."
            ),
        )

    async def propose_restart(
        self,
        *,
        project_id: uuid.UUID,
        payload: RestartWorkloadRequest,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> GovernedOperationSubmitOut:
        ctx = await resolve_project_connection(self.session, self.workspace_id, project_id)

        if payload.resource_kind == "Container":
            action_name = "docker.restart_container"
            params = {"container_name": payload.name}
            affected = {"kind": "Container", "name": payload.name}
        else:
            action_name = "k8s.rollout_restart"
            params = {"namespace": payload.namespace, "deployment": payload.name}
            affected = {
                "kind": "Deployment",
                "namespace": payload.namespace,
                "name": payload.name,
            }

        require_ready_connection(ctx, action_name)

        approval = await create_governed_operation_request(
            self.session,
            workspace_id=self.workspace_id,
            project_id=project_id,
            actor_user_id=actor_user_id,
            action_name=action_name,
            parameters=params,
            affected_resource=affected,
            problem_summary=f"Restart {payload.resource_kind} '{payload.name}'",
            rationale=payload.rationale,
            expected_result=(
                f"{payload.resource_kind} '{payload.name}' restarts cleanly and is Ready."
            ),
            potential_risks="Brief service interruption during workload restart.",
            request_reason=f"Restart {payload.name}: {payload.rationale}",
            audit_category="operations",
            audit_event_type="operations.restart_requested",
            correlation_id=correlation_id,
        )
        return GovernedOperationSubmitOut(
            approval_request=approval,
            governance_note=(
                "Restart proposal submitted for human approval. "
                "No workload restart occurs until approved and executed."
            ),
        )
