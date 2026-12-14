import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db_session
from app.modules.audit.schemas import AuditListOut, AuditRecordOut, AuditSummaryOut
from app.modules.audit.service import AuditService
from app.modules.rbac.dependencies import WorkspaceContext, require_permission

router = APIRouter(
    prefix="/workspaces/{workspace_id}/audit",
    tags=["Audit"],
)


@router.get("/summary", response_model=AuditSummaryOut)
async def get_audit_summary(
    workspace_id: uuid.UUID,
    _ctx: WorkspaceContext = Depends(require_permission("audit.read")),
    session: AsyncSession = Depends(get_db_session),
) -> AuditSummaryOut:
    """Return workspace audit category and outcome summary counts."""
    return await AuditService(session, workspace_id).get_summary()


@router.get("", response_model=AuditListOut)
async def list_audit_records(
    workspace_id: uuid.UUID,
    category: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    outcome: str | None = Query(default=None),
    actor_id: str | None = Query(default=None),
    project_id: uuid.UUID | None = Query(default=None),
    start_time: datetime | None = Query(default=None),
    end_time: datetime | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _ctx: WorkspaceContext = Depends(require_permission("audit.read")),
    session: AsyncSession = Depends(get_db_session),
) -> AuditListOut:
    """Query append-only workspace audit history."""
    return await AuditService(session, workspace_id).list_records(
        category=category,
        event_type=event_type,
        outcome=outcome,
        actor_id=actor_id,
        project_id=project_id,
        start_time=start_time,
        end_time=end_time,
        q=q,
        limit=limit,
        offset=offset,
    )


@router.get("/export", response_model=list[AuditRecordOut])
async def export_audit_records(
    workspace_id: uuid.UUID,
    category: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=500),
    _ctx: WorkspaceContext = Depends(require_permission("audit.export")),
    session: AsyncSession = Depends(get_db_session),
) -> list[AuditRecordOut]:
    """Export scoped workspace audit records."""
    res = await AuditService(session, workspace_id).list_records(
        category=category, limit=limit, offset=0
    )
    return [AuditRecordOut.model_validate(item) for item in res.items]
