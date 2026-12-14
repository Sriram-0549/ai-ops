import uuid
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import TenantRepository
from app.modules.approvals.models import (
    ApprovalDecision,
    ApprovalHistoryEvent,
    ApprovalRequest,
)


class ApprovalTenantRepository(TenantRepository[ApprovalRequest]):
    model = ApprovalRequest

    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        super().__init__(session, workspace_id)

    async def get_by_id(
        self,
        project_id: uuid.UUID,
        approval_id: uuid.UUID,
    ) -> ApprovalRequest | None:
        stmt = self.scoped_select().where(
            ApprovalRequest.project_id == project_id,
            ApprovalRequest.id == approval_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_id_for_update(
        self,
        project_id: uuid.UUID,
        approval_id: uuid.UUID,
    ) -> ApprovalRequest | None:
        stmt = self.scoped_select().where(
            ApprovalRequest.project_id == project_id,
            ApprovalRequest.id == approval_id,
        )
        bind = self.session.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def transition_pending_status(
        self,
        project_id: uuid.UUID,
        approval_id: uuid.UUID,
        *,
        new_status: str,
        decided_at: datetime,
    ) -> bool:
        stmt = (
            update(ApprovalRequest)
            .where(
                ApprovalRequest.workspace_id == self.workspace_id,
                ApprovalRequest.project_id == project_id,
                ApprovalRequest.id == approval_id,
                ApprovalRequest.status == "pending",
            )
            .values(status=new_status, decided_at=decided_at)
        )
        res = await self.session.execute(stmt)
        return int(res.rowcount or 0) == 1

    async def find_pending_for_proposal(
        self,
        project_id: uuid.UUID,
        proposal_id: uuid.UUID,
    ) -> ApprovalRequest | None:
        stmt = (
            self.scoped_select()
            .where(
                ApprovalRequest.project_id == project_id,
                ApprovalRequest.proposal_id == proposal_id,
                ApprovalRequest.status == "pending",
            )
            .order_by(ApprovalRequest.created_at.desc())
        )
        return (await self.session.execute(stmt)).scalars().first()

    async def list_expired_pending(
        self,
        project_id: uuid.UUID,
        now: datetime,
    ) -> list[ApprovalRequest]:
        stmt = self.scoped_select().where(
            ApprovalRequest.project_id == project_id,
            ApprovalRequest.status == "pending",
            ApprovalRequest.expires_at <= now,
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_requests(
        self,
        project_id: uuid.UUID,
        *,
        status: str | None = None,
        requested_by: uuid.UUID | None = None,
        reviewer_id: uuid.UUID | None = None,
        incident_id: uuid.UUID | None = None,
        expired_only: bool | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[ApprovalRequest], int]:
        stmt = self.scoped_select().where(ApprovalRequest.project_id == project_id)
        if status:
            stmt = stmt.where(ApprovalRequest.status == status)
        if requested_by:
            stmt = stmt.where(ApprovalRequest.requested_by == requested_by)
        if incident_id:
            stmt = stmt.where(ApprovalRequest.incident_id == incident_id)
        if expired_only is True:
            stmt = stmt.where(ApprovalRequest.status == "expired")
        elif expired_only is False:
            stmt = stmt.where(ApprovalRequest.status != "expired")
        if created_after:
            stmt = stmt.where(ApprovalRequest.created_at >= created_after)
        if created_before:
            stmt = stmt.where(ApprovalRequest.created_at <= created_before)
        if reviewer_id:
            decided_ids = select(ApprovalDecision.approval_request_id).where(
                ApprovalDecision.workspace_id == self.workspace_id,
                ApprovalDecision.project_id == project_id,
                ApprovalDecision.decided_by == reviewer_id,
            )
            stmt = stmt.where(ApprovalRequest.id.in_(decided_ids))

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = int((await self.session.execute(count_stmt)).scalar_one() or 0)
        rows = (
            (
                await self.session.execute(
                    stmt.order_by(ApprovalRequest.created_at.desc()).offset(offset).limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return list(rows), total

    async def get_overview(self, project_id: uuid.UUID) -> dict[str, int]:
        stmt = (
            select(ApprovalRequest.status, func.count(ApprovalRequest.id))
            .where(
                ApprovalRequest.workspace_id == self.workspace_id,
                ApprovalRequest.project_id == project_id,
            )
            .group_by(ApprovalRequest.status)
        )
        rows = (await self.session.execute(stmt)).all()
        counts = {
            "total": 0,
            "pending": 0,
            "approved": 0,
            "rejected": 0,
            "expired": 0,
            "cancelled": 0,
        }
        for row_status, cnt in rows:
            val = int(cnt or 0)
            counts["total"] += val
            if row_status in counts:
                counts[row_status] = val
        return counts

    async def list_decisions(self, approval_request_id: uuid.UUID) -> list[ApprovalDecision]:
        stmt = (
            select(ApprovalDecision)
            .where(
                ApprovalDecision.workspace_id == self.workspace_id,
                ApprovalDecision.approval_request_id == approval_request_id,
            )
            .order_by(ApprovalDecision.decided_at.asc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_decisions_map(
        self,
        approval_request_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, list[ApprovalDecision]]:
        if not approval_request_ids:
            return {}
        stmt = (
            select(ApprovalDecision)
            .where(
                ApprovalDecision.workspace_id == self.workspace_id,
                ApprovalDecision.approval_request_id.in_(approval_request_ids),
            )
            .order_by(ApprovalDecision.decided_at.asc())
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        grouped: dict[uuid.UUID, list[ApprovalDecision]] = {aid: [] for aid in approval_request_ids}
        for row in rows:
            grouped.setdefault(row.approval_request_id, []).append(row)
        return grouped

    async def get_decision_by_reviewer(
        self,
        approval_request_id: uuid.UUID,
        reviewer_id: uuid.UUID,
    ) -> ApprovalDecision | None:
        stmt = select(ApprovalDecision).where(
            ApprovalDecision.workspace_id == self.workspace_id,
            ApprovalDecision.approval_request_id == approval_request_id,
            ApprovalDecision.decided_by == reviewer_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_history(
        self,
        approval_request_id: uuid.UUID,
        limit: int = 100,
    ) -> list[ApprovalHistoryEvent]:
        stmt = (
            select(ApprovalHistoryEvent)
            .where(
                ApprovalHistoryEvent.workspace_id == self.workspace_id,
                ApprovalHistoryEvent.approval_request_id == approval_request_id,
            )
            .order_by(ApprovalHistoryEvent.created_at.asc())
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())
