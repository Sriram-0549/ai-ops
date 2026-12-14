import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import rate_limit
from app.db.session import get_db_session
from app.modules.approvals.schemas import (
    ApprovalCancelRequest,
    ApprovalDecisionCreate,
    ApprovalHistoryEventOut,
    ApprovalListOut,
    ApprovalOverviewOut,
    ApprovalRequestCreate,
    ApprovalRequestOut,
    ApprovalSnapshotOut,
)
from app.modules.approvals.service import ApprovalService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

router = APIRouter(
    prefix="/workspaces/{workspace_id}/projects/{project_id}/approvals",
    tags=["Approvals"],
)


def _correlation_id(request: Request) -> str | None:
    return getattr(request.state, "correlation_id", None) or request.headers.get("X-Request-ID")


@router.get("/overview", response_model=ApprovalOverviewOut)
async def get_approvals_overview(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("approvals.read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApprovalOverviewOut:
    """Return status summary counts for formal approval requests in this project."""
    return await ApprovalService(session, workspace_id).get_overview(project_id)


@router.post(
    "",
    response_model=ApprovalRequestOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("approvals_request"))],
)
async def create_approval_request(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    payload: ApprovalRequestCreate,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("approvals.request")),
    session: AsyncSession = Depends(get_db_session),
) -> ApprovalRequestOut:
    """Create a formal approval request with an immutable SHA-256 proposal snapshot."""
    return await ApprovalService(session, workspace_id).create_request(
        project_id=project_id,
        payload=payload,
        actor_user_id=ctx.user.id,
        correlation_id=_correlation_id(request),
    )


@router.get("", response_model=ApprovalListOut)
async def list_approval_requests(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    approval_status: str | None = Query(default=None, alias="status"),
    requested_by: uuid.UUID | None = Query(default=None),
    reviewer_id: uuid.UUID | None = Query(default=None),
    incident_id: uuid.UUID | None = Query(default=None),
    expired_only: bool | None = Query(default=None),
    created_after: datetime | None = Query(default=None),
    created_before: datetime | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _ctx: WorkspaceContext = Depends(require_permission("approvals.read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApprovalListOut:
    """List and filter formal approval requests in this project."""
    return await ApprovalService(session, workspace_id).list_requests(
        project_id,
        status_filter=approval_status,
        requested_by=requested_by,
        reviewer_id=reviewer_id,
        incident_id=incident_id,
        expired_only=expired_only,
        created_after=created_after,
        created_before=created_before,
        limit=limit,
        offset=offset,
    )


@router.get("/{approval_id}", response_model=ApprovalRequestOut)
async def get_approval_request(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    approval_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("approvals.read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApprovalRequestOut:
    """Retrieve a single formal approval request and its recorded decisions."""
    return await ApprovalService(session, workspace_id).get_request(project_id, approval_id)


@router.get("/{approval_id}/snapshot", response_model=ApprovalSnapshotOut)
async def get_approval_snapshot(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    approval_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("approvals.read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApprovalSnapshotOut:
    """Inspect the immutable proposal snapshot and verify its SHA-256 hash."""
    return await ApprovalService(session, workspace_id).get_snapshot(project_id, approval_id)


@router.get("/{approval_id}/history", response_model=list[ApprovalHistoryEventOut])
async def get_approval_history(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    approval_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("approvals.read")),
    session: AsyncSession = Depends(get_db_session),
) -> list[ApprovalHistoryEventOut]:
    """Retrieve the append-only lifecycle history for an approval request."""
    events = await ApprovalService(session, workspace_id).get_history(project_id, approval_id)
    return [ApprovalHistoryEventOut.model_validate(e) for e in events]


@router.post(
    "/{approval_id}/approve",
    response_model=ApprovalRequestOut,
    dependencies=[Depends(rate_limit("approvals_decide"))],
)
async def approve_request(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    approval_id: uuid.UUID,
    payload: ApprovalDecisionCreate,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("approvals.decide")),
    session: AsyncSession = Depends(get_db_session),
) -> ApprovalRequestOut:
    """Approve an approval request (governance only; never executes actions)."""
    return await ApprovalService(session, workspace_id).decide(
        project_id=project_id,
        approval_id=approval_id,
        decision_choice="approve",
        comment=payload.comment,
        actor_user_id=ctx.user.id,
        actor_role_slug=ctx.role_slug,
        correlation_id=_correlation_id(request),
    )


@router.post(
    "/{approval_id}/reject",
    response_model=ApprovalRequestOut,
    dependencies=[Depends(rate_limit("approvals_decide"))],
)
async def reject_request(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    approval_id: uuid.UUID,
    payload: ApprovalDecisionCreate,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("approvals.decide")),
    session: AsyncSession = Depends(get_db_session),
) -> ApprovalRequestOut:
    """Reject an approval request (governance only; never executes actions)."""
    return await ApprovalService(session, workspace_id).decide(
        project_id=project_id,
        approval_id=approval_id,
        decision_choice="reject",
        comment=payload.comment,
        actor_user_id=ctx.user.id,
        actor_role_slug=ctx.role_slug,
        correlation_id=_correlation_id(request),
    )


@router.post(
    "/{approval_id}/cancel",
    response_model=ApprovalRequestOut,
    dependencies=[Depends(rate_limit("approvals_request"))],
)
async def cancel_request(
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    approval_id: uuid.UUID,
    payload: ApprovalCancelRequest,
    request: Request,
    ctx: WorkspaceContext = Depends(require_permission("approvals.request")),
    session: AsyncSession = Depends(get_db_session),
) -> ApprovalRequestOut:
    """Cancel a pending approval request."""
    return await ApprovalService(session, workspace_id).cancel(
        project_id=project_id,
        approval_id=approval_id,
        reason=payload.reason,
        actor_user_id=ctx.user.id,
        actor_permissions=ctx.permissions,
        correlation_id=_correlation_id(request),
    )
