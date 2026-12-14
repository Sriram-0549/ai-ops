import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repository import TenantRepository
from app.modules.executions.models import ExecutionAuditEvent, ExecutionJob


class ExecutionTenantRepository(TenantRepository[ExecutionJob]):
    model = ExecutionJob

    def __init__(self, session: AsyncSession, workspace_id: uuid.UUID) -> None:
        super().__init__(session, workspace_id)

    async def get_by_id(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
    ) -> ExecutionJob | None:
        stmt = self.scoped_select().where(
            ExecutionJob.project_id == project_id,
            ExecutionJob.id == execution_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_approval_id(
        self,
        project_id: uuid.UUID,
        approval_request_id: uuid.UUID,
    ) -> ExecutionJob | None:
        stmt = self.scoped_select().where(
            ExecutionJob.project_id == project_id,
            ExecutionJob.approval_request_id == approval_request_id,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def get_by_idempotency_key(
        self,
        project_id: uuid.UUID,
        idempotency_key: str,
    ) -> ExecutionJob | None:
        stmt = self.scoped_select().where(
            ExecutionJob.project_id == project_id,
            ExecutionJob.idempotency_key == idempotency_key,
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def transition_status(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        *,
        expected_statuses: tuple[str, ...],
        new_status: str,
    ) -> bool:
        stmt = (
            update(ExecutionJob)
            .where(
                ExecutionJob.workspace_id == self.workspace_id,
                ExecutionJob.project_id == project_id,
                ExecutionJob.id == execution_id,
                ExecutionJob.status.in_(expected_statuses),
            )
            .values(status=new_status)
        )
        res = await self.session.execute(stmt)
        return int(res.rowcount or 0) == 1

    async def list_jobs(
        self,
        project_id: uuid.UUID,
        *,
        status: str | None = None,
        approval_request_id: uuid.UUID | None = None,
        incident_id: uuid.UUID | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[ExecutionJob], int]:
        stmt = self.scoped_select().where(ExecutionJob.project_id == project_id)
        if status:
            stmt = stmt.where(ExecutionJob.status == status)
        if approval_request_id:
            stmt = stmt.where(ExecutionJob.approval_request_id == approval_request_id)
        if incident_id:
            stmt = stmt.where(ExecutionJob.incident_id == incident_id)

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = int((await self.session.execute(count_stmt)).scalar_one() or 0)
        rows = (
            (
                await self.session.execute(
                    stmt.order_by(ExecutionJob.created_at.desc()).offset(offset).limit(limit)
                )
            )
            .scalars()
            .all()
        )
        return list(rows), total

    async def get_overview(self, project_id: uuid.UUID) -> dict[str, int]:
        stmt = (
            select(ExecutionJob.status, func.count(ExecutionJob.id))
            .where(
                ExecutionJob.workspace_id == self.workspace_id,
                ExecutionJob.project_id == project_id,
            )
            .group_by(ExecutionJob.status)
        )
        rows = (await self.session.execute(stmt)).all()
        counts = {
            "total": 0,
            "pending": 0,
            "running": 0,
            "succeeded": 0,
            "failed": 0,
            "verification_failed": 0,
            "timed_out": 0,
            "cancelled": 0,
        }
        for row_status, cnt in rows:
            val = int(cnt or 0)
            counts["total"] += val
            if row_status in counts:
                counts[row_status] = val
            elif row_status in ("validating", "authorized", "queued"):
                counts["pending"] += val
        return counts

    async def list_audit(
        self,
        execution_job_id: uuid.UUID,
        limit: int = 100,
    ) -> list[ExecutionAuditEvent]:
        stmt = (
            select(ExecutionAuditEvent)
            .where(
                ExecutionAuditEvent.workspace_id == self.workspace_id,
                ExecutionAuditEvent.execution_job_id == execution_job_id,
            )
            .order_by(ExecutionAuditEvent.created_at.asc())
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())
