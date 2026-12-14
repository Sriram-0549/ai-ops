import asyncio
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.base import utcnow
from app.modules.admin.service import get_effective_workspace_config
from app.modules.ai_agent.repository import AIAgentTenantRepository
from app.modules.approvals.models import ApprovalDecision, ApprovalRequest
from app.modules.approvals.repository import ApprovalTenantRepository
from app.modules.approvals.snapshot import verify_proposal_snapshot
from app.modules.audit.service import AuditService
from app.modules.deployments.connection_context import (
    require_ready_connection,
    resolve_project_connection,
)
from app.modules.executions.adapter import (
    ExecutionAdapter,
    MockExecutionAdapter,
    redact_secrets,
)
from app.modules.executions.models import ExecutionAuditEvent, ExecutionJob
from app.modules.executions.registry import (
    ACTION_REGISTRY,
    ActionSpec,
    validate_allowlisted_action,
)
from app.modules.executions.repository import ExecutionTenantRepository
from app.modules.executions.schemas import (
    ActionSpecOut,
    ExecutionListOut,
    ExecutionOverviewOut,
    ExecutionTriggerRequest,
)
from app.modules.incidents.models import IncidentTimelineEvent
from app.modules.notifications.service import NotificationService
from app.modules.projects.repository import ProjectTenantRepository

settings = get_settings()


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class ExecutionService:
    def __init__(
        self,
        session: AsyncSession,
        workspace_id: uuid.UUID,
        adapter: ExecutionAdapter | None = None,
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.adapter: ExecutionAdapter = adapter or MockExecutionAdapter()
        self.repo = ExecutionTenantRepository(session, workspace_id)
        self.approval_repo = ApprovalTenantRepository(session, workspace_id)
        self.ai_repo = AIAgentTenantRepository(session, workspace_id)
        self.project_repo = ProjectTenantRepository(session, workspace_id)

    async def _ensure_project(self, project_id: uuid.UUID) -> None:
        if not await self.project_repo.get_by_id(project_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found in workspace",
            )

    def _add_audit(
        self,
        *,
        project_id: uuid.UUID,
        execution_job_id: uuid.UUID,
        event_type: str,
        actor_type: str,
        actor_id: str | None,
        summary: str,
        correlation_id: str | None = None,
        metadata: dict | None = None,
    ) -> ExecutionAuditEvent:
        ev = ExecutionAuditEvent(
            workspace_id=self.workspace_id,
            project_id=project_id,
            execution_job_id=execution_job_id,
            event_type=event_type,
            actor_type=actor_type,
            actor_id=actor_id,
            correlation_id=correlation_id,
            summary=redact_secrets(summary) or "",
            metadata_json=metadata or {},
        )
        self.session.add(ev)
        return ev

    async def _validate_execution_authority(
        self,
        *,
        project_id: uuid.UUID,
        approval_request_id: uuid.UUID,
        actor_permissions: set[str],
    ) -> tuple[ApprovalRequest, ApprovalDecision, ActionSpec, dict]:
        approval = await self.approval_repo.get_by_id(project_id, approval_request_id)
        if not approval:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found in project",
            )

        now = utcnow()
        if _as_utc(approval.expires_at) <= now:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approval request has expired and cannot authorize execution",
            )

        if approval.status != "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Execution blocked: approval request status is '{approval.status}', "
                    "not 'approved'"
                ),
            )

        decisions = await self.approval_repo.list_decisions(approval.id)
        valid_decision = next((d for d in decisions if d.decision == "approve"), None)
        if valid_decision is None or len(decisions) != 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Execution blocked: no single valid approve decision found",
            )

        ws_cfg = await get_effective_workspace_config(self.session, self.workspace_id)
        prevent_self = (
            ws_cfg.prevent_self_approval
            if ws_cfg is not None
            else settings.approval_prevent_self_approval
        )
        if prevent_self and valid_decision.decided_by == approval.requested_by:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Execution blocked: approval decision violates separation of duties",
            )

        proposal = await self.ai_repo.get_proposal(project_id, approval.proposal_id)
        ok, err_msg = verify_proposal_snapshot(approval, proposal)
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=err_msg or "Execution blocked: snapshot verification failed",
            )

        snap = approval.proposal_snapshot_json
        action_name = str(snap.get("proposed_action", ""))
        raw_params = snap.get("parameters") or {}
        affected = snap.get("affected_resource") or {}
        try:
            spec, clean_params = validate_allowlisted_action(
                action_name,
                raw_params,
                affected_resource=affected if isinstance(affected, dict) else None,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Execution policy rejected action: {exc}",
            ) from exc

        if spec.required_permission not in actor_permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required permission '{spec.required_permission}'",
            )

        return approval, valid_decision, spec, clean_params

    async def trigger_execution(
        self,
        *,
        project_id: uuid.UUID,
        payload: ExecutionTriggerRequest,
        actor_user_id: uuid.UUID,
        actor_permissions: set[str],
        correlation_id: str | None = None,
    ) -> ExecutionJob:
        await self._ensure_project(project_id)

        idem_key = payload.idempotency_key or f"exec-{payload.approval_request_id}"
        existing_idem = await self.repo.get_by_idempotency_key(project_id, idem_key)
        if existing_idem is not None:
            if existing_idem.approval_request_id != payload.approval_request_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency key already used for a different approval request",
                )
            return existing_idem

        existing_for_approval = await self.repo.get_by_approval_id(
            project_id, payload.approval_request_id
        )
        if existing_for_approval is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This approval request has already been executed or queued",
            )

        approval, decision, spec, clean_params = await self._validate_execution_authority(
            project_id=project_id,
            approval_request_id=payload.approval_request_id,
            actor_permissions=actor_permissions,
        )

        if self.adapter.mode == "kubernetes":
            conn_ctx = await resolve_project_connection(self.session, self.workspace_id, project_id)
            require_ready_connection(conn_ctx, spec.action_id)

        job = ExecutionJob(
            workspace_id=self.workspace_id,
            project_id=project_id,
            approval_request_id=approval.id,
            decision_id=decision.id,
            proposal_id=approval.proposal_id,
            incident_id=approval.incident_id,
            initiated_by=actor_user_id,
            idempotency_key=idem_key,
            action_name=spec.action_id,
            resource_type=spec.resource_type,
            validated_parameters_json=clean_params,
            snapshot_sha256=approval.snapshot_sha256,
            adapter_mode=self.adapter.mode,
            status="authorized",
            verification_status="pending",
            verification_details_json={},
            started_at=utcnow(),
        )
        self.session.add(job)
        try:
            await self.session.flush()
        except IntegrityError as exc:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Duplicate or concurrent execution blocked for this approval",
            ) from exc

        self._add_audit(
            project_id=project_id,
            execution_job_id=job.id,
            event_type="execution_authorized",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary=(
                f"Authorized allowlisted action '{spec.action_id}' from verified "
                f"approval {str(approval.id)[:8]}."
            ),
            metadata={
                "approval_request_id": str(approval.id),
                "decision_id": str(decision.id),
                "snapshot_sha256": approval.snapshot_sha256,
                "adapter_mode": self.adapter.mode,
            },
        )

        job.status = "running"
        self._add_audit(
            project_id=project_id,
            execution_job_id=job.id,
            event_type="execution_started",
            actor_type="system",
            actor_id=None,
            correlation_id=correlation_id,
            summary=f"Started '{spec.action_id}' via {self.adapter.mode} adapter.",
        )

        # Commit authorized/running state BEFORE adapter I/O so no DB transaction or row
        # lock is held while external execution or verification runs.
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Duplicate or concurrent execution blocked for this approval",
            ) from exc
        await self.session.refresh(job)

        try:
            exec_res = await asyncio.wait_for(
                self.adapter.execute(spec.action_id, clean_params),
                timeout=spec.timeout_seconds,
            )
        except TimeoutError:
            job.status = "timed_out"
            job.verification_status = "skipped"
            job.error_message = f"Execution timed out after {spec.timeout_seconds}s."
            job.completed_at = utcnow()
            self._add_audit(
                project_id=project_id,
                execution_job_id=job.id,
                event_type="execution_timed_out",
                actor_type="system",
                actor_id=None,
                correlation_id=correlation_id,
                summary=job.error_message,
            )
            await self._finalize_and_commit(job, approval, correlation_id)
            return job
        except Exception as exc:
            job.status = "failed"
            job.verification_status = "skipped"
            job.error_message = redact_secrets(str(exc))
            job.completed_at = utcnow()
            self._add_audit(
                project_id=project_id,
                execution_job_id=job.id,
                event_type="execution_failed",
                actor_type="system",
                actor_id=None,
                correlation_id=correlation_id,
                summary=f"Execution raised error: {job.error_message}",
            )
            await self._finalize_and_commit(job, approval, correlation_id)
            return job

        if exec_res.accepted and not exec_res.completed and not exec_res.error:
            job.status = "queued"
            job.verification_status = "pending"
            job.result_summary = redact_secrets(exec_res.output_summary)
            self._add_audit(
                project_id=project_id,
                execution_job_id=job.id,
                event_type="execution_queued",
                actor_type="system",
                actor_id=None,
                correlation_id=correlation_id,
                summary=job.result_summary or "Queued for authenticated connector execution.",
            )
            await self.session.commit()
            await self.session.refresh(job)
            return job

        if not exec_res.completed or exec_res.error:
            job.status = "failed"
            job.verification_status = "skipped"
            job.result_summary = redact_secrets(exec_res.output_summary)
            job.error_message = redact_secrets(exec_res.error or "Execution did not complete.")
            job.completed_at = utcnow()
            self._add_audit(
                project_id=project_id,
                execution_job_id=job.id,
                event_type="execution_failed",
                actor_type="system",
                actor_id=None,
                correlation_id=correlation_id,
                summary=job.error_message or "Execution failed.",
            )
            await self._finalize_and_commit(job, approval, correlation_id)
            return job

        job.result_summary = redact_secrets(exec_res.output_summary)
        self._add_audit(
            project_id=project_id,
            execution_job_id=job.id,
            event_type="execution_completed",
            actor_type="system",
            actor_id=None,
            correlation_id=correlation_id,
            summary=job.result_summary or "Execution completed; running verification.",
        )

        # Outcome verification stage: never mark succeeded without verified outcome
        try:
            ver_res = await asyncio.wait_for(
                self.adapter.verify(spec.action_id, clean_params),
                timeout=spec.timeout_seconds,
            )
        except Exception as exc:
            job.status = "verification_failed"
            job.verification_status = "failed"
            job.error_message = redact_secrets(f"Verification error: {exc}")
            job.completed_at = utcnow()
            self._add_audit(
                project_id=project_id,
                execution_job_id=job.id,
                event_type="execution_verification_failed",
                actor_type="system",
                actor_id=None,
                correlation_id=correlation_id,
                summary=job.error_message or "Verification failed.",
            )
            await self._finalize_and_commit(job, approval, correlation_id)
            return job

        job.verification_details_json = ver_res.details
        job.completed_at = utcnow()
        if ver_res.verified:
            job.status = "succeeded"
            job.verification_status = "verified"
            self._add_audit(
                project_id=project_id,
                execution_job_id=job.id,
                event_type="execution_verified",
                actor_type="system",
                actor_id=None,
                correlation_id=correlation_id,
                summary=redact_secrets(ver_res.summary) or "Outcome verified.",
            )
        else:
            job.status = "verification_failed"
            job.verification_status = "failed"
            job.error_message = redact_secrets(ver_res.summary)
            self._add_audit(
                project_id=project_id,
                execution_job_id=job.id,
                event_type="execution_verification_failed",
                actor_type="system",
                actor_id=None,
                correlation_id=correlation_id,
                summary=job.error_message or "Post-execution verification failed.",
            )

        await self._finalize_and_commit(job, approval, correlation_id)
        return job

    async def complete_connector_execution(
        self,
        *,
        project_id: uuid.UUID,
        job_id: uuid.UUID,
        connector_id: uuid.UUID,
        completed: bool,
        verified: bool,
        output_summary: str,
        error: str | None,
        verification_summary: str,
        verification_details: dict,
        correlation_id: str | None = None,
    ) -> ExecutionJob:
        """Finalize a queued kubernetes execution job from an authenticated connector."""
        job = await self.repo.get_by_id(project_id, job_id)
        if not job:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Execution job not found in project",
            )
        if job.adapter_mode != "kubernetes":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Execution job is not managed by the connector adapter",
            )
        if job.status not in {"queued", "running"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Execution job is already in terminal state '{job.status}'",
            )

        approval = await self.approval_repo.get_by_id(project_id, job.approval_request_id)
        if not approval:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found for execution job",
            )

        job.result_summary = redact_secrets(output_summary)
        job.verification_details_json = {
            **verification_details,
            "connector_id": str(connector_id),
        }
        job.completed_at = utcnow()

        if not completed or error:
            job.status = "failed"
            job.verification_status = "skipped"
            job.error_message = redact_secrets(error or "Connector execution failed.")
            self._add_audit(
                project_id=project_id,
                execution_job_id=job.id,
                event_type="execution_failed",
                actor_type="connector",
                actor_id=str(connector_id),
                correlation_id=correlation_id,
                summary=job.error_message or "Connector execution failed.",
            )
        elif not verified:
            job.status = "verification_failed"
            job.verification_status = "failed"
            job.error_message = redact_secrets(
                verification_summary or "Kubernetes rollout verification failed."
            )
            self._add_audit(
                project_id=project_id,
                execution_job_id=job.id,
                event_type="execution_verification_failed",
                actor_type="connector",
                actor_id=str(connector_id),
                correlation_id=correlation_id,
                summary=job.error_message or "Kubernetes rollout verification failed.",
            )
        else:
            job.status = "succeeded"
            job.verification_status = "verified"
            self._add_audit(
                project_id=project_id,
                execution_job_id=job.id,
                event_type="execution_verified",
                actor_type="connector",
                actor_id=str(connector_id),
                correlation_id=correlation_id,
                summary=redact_secrets(verification_summary)
                or "Kubernetes rollout verified by connector.",
            )

        await self._finalize_and_commit(job, approval, correlation_id)
        return job

    async def _finalize_and_commit(
        self,
        job: ExecutionJob,
        approval: ApprovalRequest,
        correlation_id: str | None,
    ) -> None:
        if approval.incident_id is not None:
            self.session.add(
                IncidentTimelineEvent(
                    workspace_id=self.workspace_id,
                    incident_id=approval.incident_id,
                    event_type=f"execution_{job.status}",
                    actor_type="system",
                    actor_id=str(job.initiated_by),
                    correlation_id=correlation_id,
                    summary=f"Execution '{job.action_name}' finished with status '{job.status}'.",
                    details_json={
                        "execution_job_id": str(job.id),
                        "approval_request_id": str(approval.id),
                        "verification_status": job.verification_status,
                    },
                )
            )
        AuditService(self.session, self.workspace_id).add_record(
            category="infrastructure_action",
            event_type=f"execution_{job.status}",
            actor_type="user",
            actor_id=str(job.initiated_by),
            project_id=job.project_id,
            target_type="execution_job",
            target_id=str(job.id),
            outcome="success" if job.status == "succeeded" else "failed",
            correlation_id=correlation_id,
            summary=(
                f"Execution '{job.action_name}' finished with status '{job.status}' "
                f"(verification: {job.verification_status})."
            ),
        )
        NotificationService(self.session, self.workspace_id).add_notification(
            notification_type="execution",
            severity="info" if job.status == "succeeded" else "critical",
            title=f"Execution {job.status.replace('_', ' ').title()}",
            message=f"Action '{job.action_name}' finished ({job.status}).",
            project_id=job.project_id,
            recipient_user_id=job.initiated_by,
            source_type="execution_job",
            source_id=str(job.id),
        )
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Concurrent execution conflict for this approval",
            ) from exc
        await self.session.refresh(job)

    async def cancel_execution(
        self,
        *,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        reason: str | None,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> ExecutionJob:
        await self._ensure_project(project_id)
        job = await self.repo.get_by_id(project_id, execution_id)
        if not job:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Execution job not found",
            )
        cancellable = ("pending", "validating", "authorized", "queued")
        transitioned = await self.repo.transition_status(
            project_id,
            job.id,
            expected_statuses=cancellable,
            new_status="cancelled",
        )
        if not transitioned:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot cancel execution job in '{job.status}' state",
            )
        self._add_audit(
            project_id=project_id,
            execution_job_id=job.id,
            event_type="execution_cancelled",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary=reason.strip() if reason else "Execution cancelled prior to running.",
        )
        await self.session.commit()
        refreshed = await self.repo.get_by_id(project_id, job.id)
        assert refreshed is not None
        return refreshed

    async def list_actions(self) -> list[ActionSpecOut]:
        return [
            ActionSpecOut(
                action_id=s.action_id,
                description=s.description,
                resource_type=s.resource_type,
                required_permission=s.required_permission,
                risk_level=s.risk_level,
                expected_outcome=s.expected_outcome,
                verification_procedure=s.verification_procedure,
                timeout_seconds=s.timeout_seconds,
            )
            for s in ACTION_REGISTRY.values()
        ]

    async def get_overview(self, project_id: uuid.UUID) -> ExecutionOverviewOut:
        await self._ensure_project(project_id)
        counts = await self.repo.get_overview(project_id)
        return ExecutionOverviewOut(**counts)

    async def list_jobs(
        self,
        project_id: uuid.UUID,
        *,
        status_filter: str | None = None,
        approval_request_id: uuid.UUID | None = None,
        incident_id: uuid.UUID | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> ExecutionListOut:
        await self._ensure_project(project_id)
        rows, total = await self.repo.list_jobs(
            project_id,
            status=status_filter,
            approval_request_id=approval_request_id,
            incident_id=incident_id,
            limit=limit,
            offset=offset,
        )
        return ExecutionListOut(items=rows, total=total, limit=limit, offset=offset)

    async def get_job(self, project_id: uuid.UUID, execution_id: uuid.UUID) -> ExecutionJob:
        await self._ensure_project(project_id)
        job = await self.repo.get_by_id(project_id, execution_id)
        if not job:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Execution job not found",
            )
        return job

    async def get_audit(
        self, project_id: uuid.UUID, execution_id: uuid.UUID
    ) -> list[ExecutionAuditEvent]:
        await self.get_job(project_id, execution_id)
        return await self.repo.list_audit(execution_id)
