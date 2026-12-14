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
    DeploymentsOverviewOut,
    DeploymentWorkloadOut,
    DeployVersionRequest,
    GovernedOperationHistoryOut,
    GovernedOperationSubmitOut,
    RollbackDeploymentRequest,
)
from app.modules.monitoring.models import InfrastructureResource

DEPLOYMENT_ACTIONS = (
    "k8s.deploy_version",
    "k8s.rollback_deployment",
    "k8s.rollout_restart",
)


def _extract_image_and_tag(details: dict) -> tuple[str | None, str | None]:
    raw_image = details.get("image")
    explicit_tag = details.get("tag")
    if isinstance(raw_image, str) and raw_image:
        if ":" in raw_image and not explicit_tag:
            img, tag = raw_image.rsplit(":", 1)
            return img, tag
        return raw_image, str(explicit_tag) if explicit_tag else None
    return None, str(explicit_tag) if explicit_tag else None


def _to_deployment_workload(res: InfrastructureResource) -> DeploymentWorkloadOut:
    d = res.details_json or {}
    image, tag = _extract_image_and_tag(d)
    return DeploymentWorkloadOut(
        id=res.id,
        name=res.name,
        namespace=res.namespace,
        runtime=res.runtime,
        status=res.status,
        is_ready=res.is_ready,
        image=image,
        tag=tag,
        desired_replicas=d.get("replicas") if isinstance(d.get("replicas"), int) else None,
        ready_replicas=(
            d.get("ready_replicas") if isinstance(d.get("ready_replicas"), int) else None
        ),
        available_replicas=(
            d.get("available_replicas") if isinstance(d.get("available_replicas"), int) else None
        ),
        revision=d.get("revision") if isinstance(d.get("revision"), int) else None,
        strategy=str(d.get("strategy")) if d.get("strategy") else None,
        collected_at=res.collected_at,
        last_successful_update_at=res.last_successful_update_at,
    )


class DeploymentService:
    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id

    async def get_overview(self, project_id: uuid.UUID) -> DeploymentsOverviewOut:
        ctx = await resolve_project_connection(self.session, self.workspace_id, project_id)
        workloads_raw = await list_project_workloads(
            self.session, self.workspace_id, project_id, ("deployment", "Deployment")
        )
        history_raw = await list_governed_operation_history(
            self.session, self.workspace_id, project_id, DEPLOYMENT_ACTIONS
        )
        pending = await list_pending_operation_approvals(
            self.session, self.workspace_id, project_id, DEPLOYMENT_ACTIONS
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

        return DeploymentsOverviewOut(
            project_id=project_id,
            connection_state=ctx.state,
            connection_reason=ctx.reason,
            provider=ctx.provider,
            connector=connector_out,
            supported_actions=[a for a in ctx.supported_actions if a in DEPLOYMENT_ACTIONS],
            workloads=[_to_deployment_workload(w) for w in workloads_raw],
            history=[GovernedOperationHistoryOut(**h) for h in history_raw],
            pending_approvals=pending,
        )

    async def propose_deploy_version(
        self,
        *,
        project_id: uuid.UUID,
        payload: DeployVersionRequest,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> GovernedOperationSubmitOut:
        ctx = await resolve_project_connection(self.session, self.workspace_id, project_id)
        require_ready_connection(ctx, "k8s.deploy_version")

        approval = await create_governed_operation_request(
            self.session,
            workspace_id=self.workspace_id,
            project_id=project_id,
            actor_user_id=actor_user_id,
            action_name="k8s.deploy_version",
            parameters={
                "namespace": payload.namespace,
                "deployment": payload.deployment,
                "image": payload.image,
                "tag": payload.tag,
            },
            affected_resource={
                "kind": "Deployment",
                "namespace": payload.namespace,
                "name": payload.deployment,
            },
            problem_summary=(
                f"Deploy {payload.image}:{payload.tag} to {payload.namespace}/{payload.deployment}"
            ),
            rationale=payload.rationale,
            expected_result=(
                f"Deployment '{payload.deployment}' rolls out '{payload.image}:{payload.tag}' "
                "and reaches Ready state."
            ),
            potential_risks="Rolling update may briefly cycle application pods.",
            request_reason=f"Deploy version {payload.tag}: {payload.rationale}",
            audit_category="deployments",
            audit_event_type="deployments.deploy_requested",
            correlation_id=correlation_id,
        )
        return GovernedOperationSubmitOut(
            approval_request=approval,
            governance_note=(
                "Deployment proposal submitted for human approval. "
                "No infrastructure change occurs until approved and executed."
            ),
        )

    async def propose_rollback(
        self,
        *,
        project_id: uuid.UUID,
        payload: RollbackDeploymentRequest,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> GovernedOperationSubmitOut:
        ctx = await resolve_project_connection(self.session, self.workspace_id, project_id)
        require_ready_connection(ctx, "k8s.rollback_deployment")

        params: dict = {
            "namespace": payload.namespace,
            "deployment": payload.deployment,
        }
        if payload.revision is not None:
            params["revision"] = payload.revision

        rev_label = f"revision {payload.revision}" if payload.revision else "previous revision"
        approval = await create_governed_operation_request(
            self.session,
            workspace_id=self.workspace_id,
            project_id=project_id,
            actor_user_id=actor_user_id,
            action_name="k8s.rollback_deployment",
            parameters=params,
            affected_resource={
                "kind": "Deployment",
                "namespace": payload.namespace,
                "name": payload.deployment,
            },
            problem_summary=(
                f"Rollback {payload.namespace}/{payload.deployment} to {rev_label}"
            ),
            rationale=payload.rationale,
            expected_result=(
                f"Deployment '{payload.deployment}' reverts to {rev_label} and stabilizes."
            ),
            potential_risks="Rollback reverts recent code/config changes.",
            request_reason=f"Rollback to {rev_label}: {payload.rationale}",
            audit_category="deployments",
            audit_event_type="deployments.rollback_requested",
            correlation_id=correlation_id,
        )
        return GovernedOperationSubmitOut(
            approval_request=approval,
            governance_note=(
                "Rollback proposal submitted for human approval. "
                "No infrastructure change occurs until approved and executed."
            ),
        )
