import uuid

from sqlalchemy import func, select

from app.db.repository import TenantRepository
from app.modules.ai_agent.models import (
    AIInvestigation,
    InvestigationFinding,
    InvestigationToolCall,
    ProposalAuditEvent,
    RemediationProposal,
)


class AIAgentTenantRepository(TenantRepository[AIInvestigation]):
    """Tenant-isolated repository for AI investigations, findings, tool calls, and proposals."""

    model = AIInvestigation

    async def list_investigations(
        self, project_id: uuid.UUID, *, limit: int = 20, offset: int = 0
    ) -> tuple[list[AIInvestigation], int]:
        base = self.scoped_select().where(AIInvestigation.project_id == project_id)
        total_res = await self.session.execute(select(func.count()).select_from(base.subquery()))
        total = int(total_res.scalar_one())
        rows = (
            await self.session.execute(
                base.order_by(AIInvestigation.created_at.desc()).limit(limit).offset(offset)
            )
        ).scalars().all()
        return list(rows), total

    async def get_investigation(
        self, project_id: uuid.UUID, investigation_id: uuid.UUID
    ) -> AIInvestigation | None:
        res = await self.session.execute(
            self.scoped_select().where(
                AIInvestigation.project_id == project_id,
                AIInvestigation.id == investigation_id,
            )
        )
        return res.scalar_one_or_none()

    async def list_tool_calls(self, investigation_id: uuid.UUID) -> list[InvestigationToolCall]:
        res = await self.session.execute(
            select(InvestigationToolCall)
            .where(
                InvestigationToolCall.workspace_id == self.workspace_id,
                InvestigationToolCall.investigation_id == investigation_id,
            )
            .order_by(InvestigationToolCall.created_at.asc())
        )
        return list(res.scalars().all())

    async def list_findings(self, investigation_id: uuid.UUID) -> list[InvestigationFinding]:
        res = await self.session.execute(
            select(InvestigationFinding)
            .where(
                InvestigationFinding.workspace_id == self.workspace_id,
                InvestigationFinding.investigation_id == investigation_id,
            )
            .order_by(InvestigationFinding.created_at.asc())
        )
        return list(res.scalars().all())

    async def list_proposals(
        self,
        project_id: uuid.UUID,
        *,
        status_filter: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[RemediationProposal], int]:
        base = select(RemediationProposal).where(
            RemediationProposal.workspace_id == self.workspace_id,
            RemediationProposal.project_id == project_id,
        )
        if status_filter:
            base = base.where(RemediationProposal.approval_status == status_filter)
        total_res = await self.session.execute(select(func.count()).select_from(base.subquery()))
        total = int(total_res.scalar_one())
        rows = (
            await self.session.execute(
                base.order_by(RemediationProposal.created_at.desc()).limit(limit).offset(offset)
            )
        ).scalars().all()
        return list(rows), total

    async def get_proposal(
        self, project_id: uuid.UUID, proposal_id: uuid.UUID
    ) -> RemediationProposal | None:
        res = await self.session.execute(
            select(RemediationProposal).where(
                RemediationProposal.workspace_id == self.workspace_id,
                RemediationProposal.project_id == project_id,
                RemediationProposal.id == proposal_id,
            )
        )
        return res.scalar_one_or_none()

    async def list_proposal_audit(self, proposal_id: uuid.UUID) -> list[ProposalAuditEvent]:
        res = await self.session.execute(
            select(ProposalAuditEvent)
            .where(
                ProposalAuditEvent.workspace_id == self.workspace_id,
                ProposalAuditEvent.proposal_id == proposal_id,
            )
            .order_by(ProposalAuditEvent.created_at.asc())
        )
        return list(res.scalars().all())
