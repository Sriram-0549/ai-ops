import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.base import utcnow
from app.modules.admin.service import get_effective_workspace_config
from app.modules.ai_agent.models import ProposalAuditEvent, RemediationProposal
from app.modules.ai_agent.repository import AIAgentTenantRepository
from app.modules.approvals.models import (
    ApprovalDecision,
    ApprovalHistoryEvent,
    ApprovalRequest,
)
from app.modules.approvals.repository import ApprovalTenantRepository
from app.modules.approvals.schemas import (
    ApprovalDecisionOut,
    ApprovalListOut,
    ApprovalOverviewOut,
    ApprovalRequestCreate,
    ApprovalRequestOut,
    ApprovalSnapshotOut,
)
from app.modules.approvals.snapshot import (
    build_proposal_snapshot,
    compute_snapshot_sha256,
    verify_proposal_snapshot,
)
from app.modules.audit.service import AuditService
from app.modules.incidents.models import IncidentTimelineEvent
from app.modules.incidents.repository import IncidentTenantRepository
from app.modules.notifications.service import NotificationService
from app.modules.projects.repository import ProjectTenantRepository

settings = get_settings()


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class ApprovalService:
    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.repo = ApprovalTenantRepository(session, workspace_id)
        self.project_repo = ProjectTenantRepository(session, workspace_id)
        self.ai_repo = AIAgentTenantRepository(session, workspace_id)
        self.incident_repo = IncidentTenantRepository(session, workspace_id)

    async def _ensure_project(self, project_id: uuid.UUID) -> None:
        project = await self.project_repo.get_by_id(project_id)
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found in workspace",
            )

    def _add_history(
        self,
        *,
        project_id: uuid.UUID,
        approval_request_id: uuid.UUID,
        event_type: str,
        actor_type: str,
        actor_id: str | None,
        summary: str,
        correlation_id: str | None = None,
        metadata: dict | None = None,
    ) -> ApprovalHistoryEvent:
        event = ApprovalHistoryEvent(
            workspace_id=self.workspace_id,
            project_id=project_id,
            approval_request_id=approval_request_id,
            event_type=event_type,
            actor_type=actor_type,
            actor_id=actor_id,
            correlation_id=correlation_id,
            summary=summary,
            metadata_json=metadata or {},
        )
        self.session.add(event)
        return event

    async def _reconcile_expiration(
        self,
        approval: ApprovalRequest,
        now: datetime | None = None,
    ) -> bool:
        current = now or utcnow()
        if approval.status == "pending" and _as_utc(approval.expires_at) <= current:
            approval.status = "expired"
            self._add_history(
                project_id=approval.project_id,
                approval_request_id=approval.id,
                event_type="approval_expired",
                actor_type="system",
                actor_id=None,
                summary="Approval request expired before a final decision was recorded.",
                metadata={"expired_at": current.isoformat()},
            )
            await self.session.flush()
            return True
        return approval.status == "expired"

    async def reconcile_project_expirations(self, project_id: uuid.UUID) -> None:
        now = utcnow()
        expired_items = await self.repo.list_expired_pending(project_id, now)
        if expired_items:
            for item in expired_items:
                await self._reconcile_expiration(item, now=now)
            await self.session.commit()

    def _serialize_request(
        self,
        approval: ApprovalRequest,
        decisions: list[ApprovalDecision],
        proposal: RemediationProposal | None,
    ) -> ApprovalRequestOut:
        ok, _ = verify_proposal_snapshot(approval, proposal)
        is_expired = approval.status == "expired" or (
            approval.status == "pending" and _as_utc(approval.expires_at) <= utcnow()
        )
        return ApprovalRequestOut(
            id=approval.id,
            workspace_id=approval.workspace_id,
            project_id=approval.project_id,
            proposal_id=approval.proposal_id,
            incident_id=approval.incident_id,
            requested_by=approval.requested_by,
            status=approval.status,
            request_reason=approval.request_reason,
            proposal_snapshot_json=approval.proposal_snapshot_json,
            snapshot_sha256=approval.snapshot_sha256,
            hash_verified=ok,
            is_expired=is_expired,
            expires_at=approval.expires_at,
            decided_at=approval.decided_at,
            created_at=approval.created_at,
            updated_at=approval.updated_at,
            decisions=[ApprovalDecisionOut.model_validate(d) for d in decisions],
        )

    async def create_request(
        self,
        *,
        project_id: uuid.UUID,
        payload: ApprovalRequestCreate,
        actor_user_id: uuid.UUID,
        correlation_id: str | None = None,
    ) -> ApprovalRequestOut:
        await self._ensure_project(project_id)

        proposal = await self.ai_repo.get_proposal(project_id, payload.proposal_id)
        if not proposal:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Remediation proposal not found in project",
            )
        if proposal.approval_status == "rejected":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot submit a rejected remediation proposal for approval",
            )

        existing = await self.repo.find_pending_for_proposal(project_id, proposal.id)
        if existing is not None:
            expired = await self._reconcile_expiration(existing)
            if not expired:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An active pending approval request already exists for this proposal",
                )

        if payload.incident_id is not None:
            incident = await self.incident_repo.get_by_id(project_id, payload.incident_id)
            if not incident:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Incident not found in project",
                )

        ws_cfg = await get_effective_workspace_config(self.session, self.workspace_id)
        snapshot = build_proposal_snapshot(proposal, payload.incident_id)
        snapshot_hash = compute_snapshot_sha256(snapshot)
        default_ttl = (
            ws_cfg.approval_ttl_minutes
            if ws_cfg is not None
            else settings.approval_default_ttl_minutes
        )
        ttl_minutes = payload.expires_in_minutes or default_ttl
        expires_at = utcnow() + timedelta(minutes=ttl_minutes)

        approval = ApprovalRequest(
            workspace_id=self.workspace_id,
            project_id=project_id,
            proposal_id=proposal.id,
            incident_id=payload.incident_id,
            requested_by=actor_user_id,
            status="pending",
            request_reason=payload.request_reason.strip(),
            proposal_snapshot_json=snapshot,
            snapshot_sha256=snapshot_hash,
            expires_at=expires_at,
        )
        self.session.add(approval)
        await self.session.flush()
        AuditService(self.session, self.workspace_id).add_record(
            category="security_event",
            event_type="approval_requested",
            actor_type="user",
            actor_id=str(actor_user_id),
            project_id=project_id,
            target_type="approval_request",
            target_id=str(approval.id),
            correlation_id=correlation_id,
            summary=f"Submitted formal approval request for '{proposal.proposed_action}'.",
        )
        if ws_cfg is None or ws_cfg.notify_on_approval:
            NotificationService(self.session, self.workspace_id).add_notification(
                notification_type="approval",
                severity="warning",
                title="Approval Request Pending",
                message=f"Action '{proposal.proposed_action}' requires human review.",
                project_id=project_id,
                source_type="approval_request",
                source_id=str(approval.id),
            )

        self._add_history(
            project_id=project_id,
            approval_request_id=approval.id,
            event_type="approval_requested",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary=(
                f"Submitted formal approval request for action '{proposal.proposed_action}'."
            ),
            metadata={
                "proposal_id": str(proposal.id),
                "snapshot_sha256": snapshot_hash,
                "expires_at": expires_at.isoformat(),
                "incident_id": str(payload.incident_id) if payload.incident_id else None,
            },
        )
        self.session.add(
            ProposalAuditEvent(
                workspace_id=self.workspace_id,
                proposal_id=proposal.id,
                actor_id=actor_user_id,
                action="approval_requested",
                comment=payload.request_reason.strip() or None,
            )
        )
        if payload.incident_id is not None:
            self.session.add(
                IncidentTimelineEvent(
                    workspace_id=self.workspace_id,
                    incident_id=payload.incident_id,
                    event_type="approval_requested",
                    actor_type="user",
                    actor_id=str(actor_user_id),
                    correlation_id=correlation_id,
                    summary=f"Formal approval requested for '{proposal.proposed_action}'.",
                    details_json={
                        "approval_request_id": str(approval.id),
                        "proposal_id": str(proposal.id),
                        "snapshot_sha256": snapshot_hash,
                    },
                )
            )

        await self.session.commit()
        await self.session.refresh(approval)
        return self._serialize_request(approval, [], proposal)

    async def get_overview(self, project_id: uuid.UUID) -> ApprovalOverviewOut:
        await self._ensure_project(project_id)
        await self.reconcile_project_expirations(project_id)
        counts = await self.repo.get_overview(project_id)
        return ApprovalOverviewOut(**counts)

    async def list_requests(
        self,
        project_id: uuid.UUID,
        *,
        status_filter: str | None = None,
        requested_by: uuid.UUID | None = None,
        reviewer_id: uuid.UUID | None = None,
        incident_id: uuid.UUID | None = None,
        expired_only: bool | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> ApprovalListOut:
        await self._ensure_project(project_id)
        await self.reconcile_project_expirations(project_id)
        rows, total = await self.repo.list_requests(
            project_id,
            status=status_filter,
            requested_by=requested_by,
            reviewer_id=reviewer_id,
            incident_id=incident_id,
            expired_only=expired_only,
            created_after=created_after,
            created_before=created_before,
            limit=limit,
            offset=offset,
        )
        decisions_map = await self.repo.list_decisions_map([r.id for r in rows])
        items: list[ApprovalRequestOut] = []
        for row in rows:
            proposal = await self.ai_repo.get_proposal(project_id, row.proposal_id)
            items.append(
                self._serialize_request(row, decisions_map.get(row.id, []), proposal)
            )
        return ApprovalListOut(items=items, total=total, limit=limit, offset=offset)

    async def get_request(
        self,
        project_id: uuid.UUID,
        approval_id: uuid.UUID,
    ) -> ApprovalRequestOut:
        await self._ensure_project(project_id)
        approval = await self.repo.get_by_id_for_update(project_id, approval_id)
        if not approval:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found",
            )
        if await self._reconcile_expiration(approval):
            await self.session.commit()
        decisions = await self.repo.list_decisions(approval.id)
        proposal = await self.ai_repo.get_proposal(project_id, approval.proposal_id)
        return self._serialize_request(approval, decisions, proposal)

    async def get_snapshot(
        self,
        project_id: uuid.UUID,
        approval_id: uuid.UUID,
    ) -> ApprovalSnapshotOut:
        await self._ensure_project(project_id)
        approval = await self.repo.get_by_id_for_update(project_id, approval_id)
        if not approval:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found",
            )
        proposal = await self.ai_repo.get_proposal(project_id, approval.proposal_id)
        ok, error_msg = verify_proposal_snapshot(approval, proposal)
        return ApprovalSnapshotOut(
            approval_request_id=approval.id,
            snapshot_sha256=approval.snapshot_sha256,
            hash_verified=ok,
            verification_error=error_msg,
            snapshot=approval.proposal_snapshot_json,
        )

    async def get_history(
        self,
        project_id: uuid.UUID,
        approval_id: uuid.UUID,
    ) -> list[ApprovalHistoryEvent]:
        await self._ensure_project(project_id)
        approval = await self.repo.get_by_id_for_update(project_id, approval_id)
        if not approval:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found",
            )
        if await self._reconcile_expiration(approval):
            await self.session.commit()
        return await self.repo.list_history(approval.id)

    async def decide(
        self,
        *,
        project_id: uuid.UUID,
        approval_id: uuid.UUID,
        decision_choice: str,
        comment: str | None,
        actor_user_id: uuid.UUID,
        actor_role_slug: str,
        correlation_id: str | None = None,
    ) -> ApprovalRequestOut:
        await self._ensure_project(project_id)
        approval = await self.repo.get_by_id_for_update(project_id, approval_id)
        if not approval:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found",
            )

        if await self._reconcile_expiration(approval):
            await self.session.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approval request has expired and cannot be decided",
            )

        if approval.status != "pending":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Approval request is already '{approval.status}'",
            )

        ws_cfg = await get_effective_workspace_config(self.session, self.workspace_id)
        prevent_self = (
            ws_cfg.prevent_self_approval
            if ws_cfg is not None
            else settings.approval_prevent_self_approval
        )
        if prevent_self and approval.requested_by == actor_user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Separation of duties: the requester cannot approve or reject "
                    "their own approval request"
                ),
            )

        existing_decision = await self.repo.get_decision_by_reviewer(approval.id, actor_user_id)
        if existing_decision is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Reviewer has already recorded a decision for this approval request",
            )

        proposal = await self.ai_repo.get_proposal(project_id, approval.proposal_id)
        ok, err_msg = verify_proposal_snapshot(approval, proposal)
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=err_msg or "Approval snapshot verification failed",
            )

        now = utcnow()
        clean_comment = comment.strip() if comment else None
        new_status = "approved" if decision_choice == "approve" else "rejected"

        transitioned = await self.repo.transition_pending_status(
            project_id,
            approval.id,
            new_status=new_status,
            decided_at=now,
        )
        if not transitioned:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approval request was already decided or modified concurrently",
            )

        decision_row = ApprovalDecision(
            workspace_id=self.workspace_id,
            project_id=project_id,
            approval_request_id=approval.id,
            decided_by=actor_user_id,
            decision=decision_choice,
            comment=clean_comment,
            audit_metadata_json={
                "role": actor_role_slug,
                "correlation_id": correlation_id,
                "snapshot_sha256": approval.snapshot_sha256,
                "execution_triggered": False,
            },
            decided_at=now,
        )
        self.session.add(decision_row)

        if proposal is not None:
            proposal.approval_status = new_status
            proposal.decided_by = actor_user_id
            proposal.decided_at = now
            proposal.decision_comment = clean_comment
            self.session.add(
                ProposalAuditEvent(
                    workspace_id=self.workspace_id,
                    proposal_id=proposal.id,
                    actor_id=actor_user_id,
                    action=f"formal_{new_status}",
                    comment=clean_comment,
                )
            )

        self._add_history(
            project_id=project_id,
            approval_request_id=approval.id,
            event_type=f"approval_{new_status}",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary=(
                f"Approval request {new_status} by reviewer "
                "(governance decision only; no action executed)."
            ),
            metadata={
                "decision": decision_choice,
                "comment": clean_comment,
                "snapshot_sha256": approval.snapshot_sha256,
                "execution_triggered": False,
            },
        )
        AuditService(self.session, self.workspace_id).add_record(
            category="security_event",
            event_type=f"approval_{new_status}",
            actor_type="user",
            actor_id=str(actor_user_id),
            project_id=project_id,
            target_type="approval_request",
            target_id=str(approval.id),
            correlation_id=correlation_id,
            summary=f"Approval request {new_status} by reviewer.",
        )
        if ws_cfg is None or ws_cfg.notify_on_approval:
            NotificationService(self.session, self.workspace_id).add_notification(
                notification_type="approval",
                severity="info" if new_status == "approved" else "warning",
                title=f"Approval Request {new_status.capitalize()}",
                message=f"Approval {str(approval.id)[:8]} was {new_status}.",
                project_id=project_id,
                recipient_user_id=approval.requested_by,
                source_type="approval_request",
                source_id=str(approval.id),
            )

        if approval.incident_id is not None:
            self.session.add(
                IncidentTimelineEvent(
                    workspace_id=self.workspace_id,
                    incident_id=approval.incident_id,
                    event_type=f"approval_{new_status}",
                    actor_type="user",
                    actor_id=str(actor_user_id),
                    correlation_id=correlation_id,
                    summary=f"Formal approval request {new_status} (no action executed).",
                    details_json={
                        "approval_request_id": str(approval.id),
                        "proposal_id": str(approval.proposal_id),
                        "decision": decision_choice,
                        "comment": clean_comment,
                    },
                )
            )

        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Concurrent decision conflict: approval request already decided",
            ) from exc

        refreshed = await self.repo.get_by_id(project_id, approval.id)
        assert refreshed is not None
        decisions = await self.repo.list_decisions(refreshed.id)
        return self._serialize_request(refreshed, decisions, proposal)

    async def cancel(
        self,
        *,
        project_id: uuid.UUID,
        approval_id: uuid.UUID,
        reason: str | None,
        actor_user_id: uuid.UUID,
        actor_permissions: set[str],
        correlation_id: str | None = None,
    ) -> ApprovalRequestOut:
        await self._ensure_project(project_id)
        approval = await self.repo.get_by_id_for_update(project_id, approval_id)
        if not approval:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found",
            )

        if approval.requested_by != actor_user_id and "approvals.decide" not in actor_permissions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the requester or an authorized approver can cancel this request",
            )

        if await self._reconcile_expiration(approval):
            await self.session.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approval request has already expired",
            )

        if approval.status != "pending":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot cancel approval request in '{approval.status}' state",
            )

        now = utcnow()
        clean_reason = reason.strip() if reason else None
        transitioned = await self.repo.transition_pending_status(
            project_id,
            approval.id,
            new_status="cancelled",
            decided_at=now,
        )
        if not transitioned:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approval request was already decided or cancelled concurrently",
            )

        self._add_history(
            project_id=project_id,
            approval_request_id=approval.id,
            event_type="approval_cancelled",
            actor_type="user",
            actor_id=str(actor_user_id),
            correlation_id=correlation_id,
            summary="Approval request cancelled before final decision.",
            metadata={"reason": clean_reason},
        )

        if approval.incident_id is not None:
            self.session.add(
                IncidentTimelineEvent(
                    workspace_id=self.workspace_id,
                    incident_id=approval.incident_id,
                    event_type="approval_cancelled",
                    actor_type="user",
                    actor_id=str(actor_user_id),
                    correlation_id=correlation_id,
                    summary="Formal approval request cancelled.",
                    details_json={
                        "approval_request_id": str(approval.id),
                        "reason": clean_reason,
                    },
                )
            )

        await self.session.commit()
        refreshed = await self.repo.get_by_id(project_id, approval.id)
        assert refreshed is not None
        decisions = await self.repo.list_decisions(refreshed.id)
        proposal = await self.ai_repo.get_proposal(project_id, refreshed.proposal_id)
        return self._serialize_request(refreshed, decisions, proposal)
