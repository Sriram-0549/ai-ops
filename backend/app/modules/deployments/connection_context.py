import uuid
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai_agent.models import ProposalAuditEvent, RemediationProposal
from app.modules.approvals.models import ApprovalDecision, ApprovalRequest
from app.modules.approvals.schemas import ApprovalRequestCreate, ApprovalRequestOut
from app.modules.approvals.service import ApprovalService
from app.modules.audit.service import AuditService
from app.modules.connectors.models import Connector
from app.modules.executions.models import ExecutionJob
from app.modules.executions.registry import validate_allowlisted_action
from app.modules.monitoring.models import InfrastructureResource
from app.modules.projects.repository import ProjectTenantRepository

ConnectionLifecycleState = Literal["no_connection", "revoked", "unavailable", "ready"]


@dataclass(frozen=True)
class ProjectConnectionContext:
    state: ConnectionLifecycleState
    reason: str
    provider: str
    active_connector: Connector | None
    connectors: list[Connector]
    supported_actions: list[str]


def _supported_actions_for_type(connector_type: str | None) -> list[str]:
    if connector_type == "kubernetes":
        return [
            "k8s.deploy_version",
            "k8s.rollback_deployment",
            "k8s.rollout_restart",
            "k8s.scale_deployment",
        ]
    if connector_type == "docker":
        return ["docker.restart_container"]
    if connector_type == "hybrid":
        return [
            "k8s.deploy_version",
            "k8s.rollback_deployment",
            "k8s.rollout_restart",
            "k8s.scale_deployment",
            "docker.restart_container",
        ]
    return []


async def resolve_project_connection(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
) -> ProjectConnectionContext:
    """Evaluate connection lifecycle state for a project with tenant isolation."""
    project_repo = ProjectTenantRepository(session, workspace_id)
    project = await project_repo.get_by_id(project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found in workspace",
        )

    rows = (
        await session.execute(
            select(Connector)
            .where(
                Connector.workspace_id == workspace_id,
                Connector.project_id == project_id,
            )
            .order_by(desc(Connector.updated_at))
        )
    ).scalars().all()

    connectors = list(rows)
    if not connectors:
        return ProjectConnectionContext(
            state="no_connection",
            reason="No infrastructure connector is registered for this project.",
            provider="none",
            active_connector=None,
            connectors=[],
            supported_actions=[],
        )

    ready = [c for c in connectors if c.is_active and c.status == "connected"]
    if ready:
        primary = ready[0]
        return ProjectConnectionContext(
            state="ready",
            reason=f"Connected via '{primary.name}' ({primary.connector_type}).",
            provider=primary.connector_type,
            active_connector=primary,
            connectors=connectors,
            supported_actions=_supported_actions_for_type(primary.connector_type),
        )

    non_revoked = [c for c in connectors if c.is_active and c.status != "revoked"]
    if non_revoked:
        primary = non_revoked[0]
        err_note = f" Last error: {primary.last_error}" if primary.last_error else ""
        return ProjectConnectionContext(
            state="unavailable",
            reason=(
                f"Connector '{primary.name}' is currently '{primary.status}'.{err_note}"
            ),
            provider=primary.connector_type,
            active_connector=primary,
            connectors=connectors,
            supported_actions=[],
        )

    primary = connectors[0]
    return ProjectConnectionContext(
        state="revoked",
        reason=(
            f"Infrastructure connection '{primary.name}' has been revoked or deactivated. "
            "Operations are disabled."
        ),
        provider=primary.connector_type,
        active_connector=primary,
        connectors=connectors,
        supported_actions=[],
    )


def require_ready_connection(ctx: ProjectConnectionContext, action_name: str) -> Connector:
    if ctx.state == "no_connection":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No application connector is connected to this project.",
        )
    if ctx.state == "revoked":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Project connector is revoked; operations are disabled.",
        )
    if ctx.state != "ready" or ctx.active_connector is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Infrastructure is unavailable: {ctx.reason}",
        )
    if action_name not in ctx.supported_actions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Action '{action_name}' is not supported by connected provider "
                f"'{ctx.provider}'."
            ),
        )
    return ctx.active_connector


async def list_project_workloads(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    kinds: tuple[str, ...],
) -> list[InfrastructureResource]:
    rows = (
        await session.execute(
            select(InfrastructureResource)
            .where(
                InfrastructureResource.workspace_id == workspace_id,
                InfrastructureResource.project_id == project_id,
                InfrastructureResource.is_deleted.is_(False),
                InfrastructureResource.resource_kind.in_(kinds),
            )
            .order_by(InfrastructureResource.namespace.asc(), InfrastructureResource.name.asc())
        )
    ).scalars().all()
    return list(rows)


async def list_governed_operation_history(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    action_names: tuple[str, ...],
    limit: int = 30,
) -> list[dict]:
    jobs = (
        await session.execute(
            select(ExecutionJob)
            .where(
                ExecutionJob.workspace_id == workspace_id,
                ExecutionJob.project_id == project_id,
                ExecutionJob.action_name.in_(action_names),
            )
            .order_by(desc(ExecutionJob.created_at))
            .limit(limit)
        )
    ).scalars().all()
    if not jobs:
        return []

    approval_ids = [j.approval_request_id for j in jobs]
    decision_ids = [j.decision_id for j in jobs]

    approvals = {
        a.id: a
        for a in (
            await session.execute(
                select(ApprovalRequest).where(ApprovalRequest.id.in_(approval_ids))
            )
        ).scalars()
    }
    decisions = {
        d.id: d
        for d in (
            await session.execute(
                select(ApprovalDecision).where(ApprovalDecision.id.in_(decision_ids))
            )
        ).scalars()
    }

    items: list[dict] = []
    for job in jobs:
        app = approvals.get(job.approval_request_id)
        dec = decisions.get(job.decision_id)
        items.append(
            {
                "execution_job_id": job.id,
                "approval_request_id": job.approval_request_id,
                "proposal_id": job.proposal_id,
                "action_name": job.action_name,
                "resource_type": job.resource_type,
                "parameters": job.validated_parameters_json,
                "adapter_mode": job.adapter_mode,
                "status": job.status,
                "verification_status": job.verification_status,
                "result_summary": job.result_summary,
                "error_message": job.error_message,
                "requested_by": app.requested_by if app else None,
                "approved_by": dec.decided_by if dec else None,
                "executed_by": job.initiated_by,
                "created_at": job.created_at,
                "started_at": job.started_at,
                "completed_at": job.completed_at,
            }
        )
    return items


async def list_pending_operation_approvals(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    action_names: tuple[str, ...],
) -> list[ApprovalRequestOut]:
    rows = (
        await session.execute(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.workspace_id == workspace_id,
                ApprovalRequest.project_id == project_id,
                ApprovalRequest.status == "pending",
            )
            .order_by(desc(ApprovalRequest.created_at))
            .limit(50)
        )
    ).scalars().all()
    svc = ApprovalService(session, workspace_id)
    matched: list[ApprovalRequestOut] = []
    for row in rows:
        snap = row.snapshot_json or {}
        if snap.get("proposed_action") in action_names:
            matched.append(await svc._to_out(row))
    return matched


async def create_governed_operation_request(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    action_name: str,
    parameters: dict,
    affected_resource: dict,
    problem_summary: str,
    rationale: str,
    expected_result: str,
    potential_risks: str,
    request_reason: str,
    audit_category: str,
    audit_event_type: str,
    correlation_id: str | None = None,
) -> ApprovalRequestOut:
    """Validate allowlisted action, create proposal + formal ApprovalRequest, and audit it."""
    try:
        spec, clean_params = validate_allowlisted_action(
            action_name,
            parameters,
            affected_resource=affected_resource,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    proposal = RemediationProposal(
        workspace_id=workspace_id,
        project_id=project_id,
        investigation_id=None,
        created_by=actor_user_id,
        problem_summary=problem_summary[:500],
        affected_resource_json=affected_resource,
        proposed_action=spec.action_id,
        parameters_json=clean_params,
        rationale=rationale,
        expected_result=expected_result[:500],
        potential_risks=potential_risks[:500],
        required_permission=spec.required_permission,
        approval_status="pending",
    )
    session.add(proposal)
    await session.flush()

    session.add(
        ProposalAuditEvent(
            workspace_id=workspace_id,
            proposal_id=proposal.id,
            actor_id=actor_user_id,
            action="created",
            comment=request_reason[:500],
        )
    )

    approval_svc = ApprovalService(session, workspace_id)
    approval_out = await approval_svc.create_request(
        project_id=project_id,
        payload=ApprovalRequestCreate(
            proposal_id=proposal.id,
            request_reason=request_reason[:500],
        ),
        actor_user_id=actor_user_id,
        correlation_id=correlation_id,
    )

    AuditService(session, workspace_id).add_record(
        category=audit_category,
        event_type=audit_event_type,
        actor_type="user",
        actor_id=str(actor_user_id),
        project_id=project_id,
        target_type=spec.resource_type,
        target_id=str(affected_resource.get("name", "")),
        outcome="success",
        correlation_id=correlation_id,
        summary=(
            f"Requested approval for '{spec.action_id}' on "
            f"{affected_resource.get('name', 'target')}"
        ),
        metadata={
            "proposal_id": str(proposal.id),
            "approval_request_id": str(approval_out.id),
            "action_name": spec.action_id,
            "parameters": clean_params,
        },
    )
    await session.commit()
    return approval_out
