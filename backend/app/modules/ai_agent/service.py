import uuid
from datetime import datetime, timezone

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import AppException
from app.modules.ai_agent.models import (
    AIInvestigation,
    ProposalAuditEvent,
    RemediationProposal,
)
from app.modules.ai_agent.provider import AIProvider, get_configured_provider
from app.modules.ai_agent.repository import AIAgentTenantRepository
from app.modules.ai_agent.schemas import (
    AIInvestigationDetailOut,
    AIInvestigationOut,
    AIProviderStatusOut,
    CreateProposalRequest,
    InvestigationFindingOut,
    InvestigationToolCallOut,
    PaginatedInvestigationsOut,
    PaginatedProposalsOut,
    ProposalAuditEventOut,
    ProposalDecisionRequest,
    RemediationProposalOut,
    StartInvestigationRequest,
)
from app.modules.ai_agent.workflow import InvestigationWorkflow
from app.modules.projects.repository import ProjectTenantRepository


class AIAgentService:
    """Service layer for AI investigations and human-gated remediation proposals."""

    def __init__(
        self,
        session: AsyncSession,
        workspace_id: uuid.UUID,
        settings: Settings | None = None,
        provider_override: AIProvider | None = None,
    ) -> None:
        self.session = session
        self.workspace_id = workspace_id
        self.settings = settings or get_settings()
        self.repo = AIAgentTenantRepository(session, workspace_id)
        self.projects = ProjectTenantRepository(session, workspace_id)
        self._provider_override = provider_override

    async def _require_project(self, project_id: uuid.UUID):
        project = await self.projects.get_by_id(project_id)
        if project is None:
            raise AppException(
                code="PROJECT_NOT_FOUND",
                message="Project not found in this workspace.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return project

    def get_provider_status(self) -> AIProviderStatusOut:
        provider = self._provider_override or get_configured_provider(self.settings)
        if provider is None:
            return AIProviderStatusOut(
                configured=False,
                available=False,
                provider=self.settings.ai_provider or None,
                model=self.settings.ai_model or None,
                status_reason=(
                    "No AI provider is configured. Set NEXUS_AI_PROVIDER and NEXUS_AI_API_KEY."
                ),
            )
        return AIProviderStatusOut(
            configured=True,
            available=True,
            provider=provider.provider_name,
            model=provider.model_name,
        )

    async def start_investigation(
        self,
        *,
        project_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: StartInvestigationRequest,
    ) -> AIInvestigationDetailOut:
        await self._require_project(project_id)
        provider = self._provider_override or get_configured_provider(self.settings)

        inv = AIInvestigation(
            workspace_id=self.workspace_id,
            project_id=project_id,
            triggered_by=actor_user_id,
            user_request=payload.user_request.strip(),
            status="queued",
        )
        self.session.add(inv)
        await self.session.flush()

        workflow = InvestigationWorkflow(
            session=self.session,
            settings=self.settings,
            provider=provider,
        )
        inv = await workflow.execute(inv)
        return await self.get_investigation_detail(project_id, inv.id)

    async def list_investigations(
        self, project_id: uuid.UUID, *, limit: int = 20, offset: int = 0
    ) -> PaginatedInvestigationsOut:
        await self._require_project(project_id)
        rows, total = await self.repo.list_investigations(project_id, limit=limit, offset=offset)
        return PaginatedInvestigationsOut(
            items=[AIInvestigationOut.model_validate(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_investigation_detail(
        self, project_id: uuid.UUID, investigation_id: uuid.UUID
    ) -> AIInvestigationDetailOut:
        await self._require_project(project_id)
        inv = await self.repo.get_investigation(project_id, investigation_id)
        if inv is None:
            raise AppException(
                code="INVESTIGATION_NOT_FOUND",
                message="AI investigation not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        findings = await self.repo.list_findings(inv.id)
        tool_calls = await self.repo.list_tool_calls(inv.id)
        return AIInvestigationDetailOut(
            investigation=AIInvestigationOut.model_validate(inv),
            findings=[InvestigationFindingOut.model_validate(f) for f in findings],
            tool_calls=[InvestigationToolCallOut.model_validate(t) for t in tool_calls],
        )

    async def cancel_investigation(
        self, project_id: uuid.UUID, investigation_id: uuid.UUID
    ) -> AIInvestigationOut:
        await self._require_project(project_id)
        inv = await self.repo.get_investigation(project_id, investigation_id)
        if inv is None:
            raise AppException(
                code="INVESTIGATION_NOT_FOUND",
                message="AI investigation not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if inv.status in {"queued", "running"}:
            inv.status = "cancelled"
            inv.completed_at = datetime.now(timezone.utc)
            await self.session.commit()
            await self.session.refresh(inv)
        return AIInvestigationOut.model_validate(inv)

    async def create_proposal(
        self,
        *,
        project_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: CreateProposalRequest,
    ) -> RemediationProposalOut:
        await self._require_project(project_id)
        if payload.investigation_id is not None:
            inv = await self.repo.get_investigation(project_id, payload.investigation_id)
            if inv is None:
                raise AppException(
                    code="INVESTIGATION_NOT_FOUND",
                    message="Referenced investigation not found in this project.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )

        proposal = RemediationProposal(
            workspace_id=self.workspace_id,
            project_id=project_id,
            investigation_id=payload.investigation_id,
            created_by=actor_user_id,
            problem_summary=payload.problem_summary.strip(),
            affected_resource_json=payload.affected_resource,
            proposed_action=payload.proposed_action,
            parameters_json=payload.parameters,
            rationale=payload.rationale.strip(),
            expected_result=payload.expected_result.strip(),
            potential_risks=payload.potential_risks.strip(),
            required_permission=payload.required_permission.strip(),
            approval_status="pending",
        )
        self.session.add(proposal)
        await self.session.flush()
        self.session.add(
            ProposalAuditEvent(
                workspace_id=self.workspace_id,
                proposal_id=proposal.id,
                actor_id=actor_user_id,
                action="created",
                comment="Manual remediation proposal created.",
            )
        )
        await self.session.commit()
        await self.session.refresh(proposal)
        return RemediationProposalOut.model_validate(proposal)

    async def list_proposals(
        self,
        project_id: uuid.UUID,
        *,
        status_filter: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedProposalsOut:
        await self._require_project(project_id)
        rows, total = await self.repo.list_proposals(
            project_id, status_filter=status_filter, limit=limit, offset=offset
        )
        return PaginatedProposalsOut(
            items=[RemediationProposalOut.model_validate(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def decide_proposal(
        self,
        *,
        project_id: uuid.UUID,
        proposal_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        decision: str,
        payload: ProposalDecisionRequest,
    ) -> RemediationProposalOut:
        del project_id, proposal_id, actor_user_id, decision, payload
        raise AppException(
            code="LEGACY_APPROVAL_RETIRED",
            message=(
                "Direct proposal approval/rejection is retired. Submit a formal approval "
                "request via POST /approvals and decide via POST /approvals/{id}/approve|reject."
            ),
            status_code=status.HTTP_410_GONE,
        )

    async def list_proposal_audit(
        self, project_id: uuid.UUID, proposal_id: uuid.UUID
    ) -> list[ProposalAuditEventOut]:
        await self._require_project(project_id)
        proposal = await self.repo.get_proposal(project_id, proposal_id)
        if proposal is None:
            raise AppException(
                code="PROPOSAL_NOT_FOUND",
                message="Remediation proposal not found in this project.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        rows = await self.repo.list_proposal_audit(proposal_id)
        return [ProposalAuditEventOut.model_validate(r) for r in rows]
