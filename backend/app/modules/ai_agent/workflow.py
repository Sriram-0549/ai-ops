from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.modules.ai_agent.models import (
    AIInvestigation,
    InvestigationFinding,
    InvestigationToolCall,
    ProposalAuditEvent,
    RemediationProposal,
)
from app.modules.ai_agent.prompt_guard import (
    SYSTEM_INSTRUCTIONS,
    fence_infrastructure_data,
    fence_user_request,
)
from app.modules.ai_agent.provider import (
    AIProvider,
    AIProviderError,
    AIProviderTimeoutError,
)
from app.modules.ai_agent.tools import ReadOnlyToolRegistry


def classify_request(user_request: str) -> str:
    text = user_request.lower()
    if any(k in text for k in ("unavailable", "down", "502", "503", "outage", "not ready")):
        return "availability"
    if any(k in text for k in ("crash", "restart", "oom", "backoff", "exit")):
        return "crash_or_restart"
    if any(k in text for k in ("cpu", "memory", "slow", "latency", "resource")):
        return "performance"
    if any(k in text for k in ("deploy", "rollout", "config", "service")):
        return "configuration"
    return "general"


def select_tools_for_classification(classification: str) -> list[tuple[str, dict]]:
    base_tools: list[tuple[str, dict]] = [
        ("get_monitoring_overview", {}),
        ("list_active_alerts", {"limit": 20}),
        ("inspect_deployments", {"limit": 25}),
        ("inspect_pods", {"limit": 25}),
        ("search_logs", {"severity": "ERROR", "limit": 25}),
        ("search_k8s_events", {"limit": 25}),
        ("get_connector_collection_status", {}),
    ]
    if classification in {"performance", "availability"}:
        base_tools.append(("get_cpu_memory_metrics", {"lookback_minutes": 60}))
        base_tools.append(("inspect_nodes", {"limit": 20}))
    if classification == "configuration":
        base_tools.append(("inspect_services", {"limit": 25}))
        base_tools.append(("get_resource_history", {"limit": 25}))
    return base_tools


class InvestigationWorkflow:
    """Structured, read-only DevOps investigation workflow with prompt-injection fences."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        settings: Settings,
        provider: AIProvider | None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.provider = provider

    async def execute(self, investigation: AIInvestigation) -> AIInvestigation:
        investigation.started_at = datetime.now(timezone.utc)
        investigation.classification = classify_request(investigation.user_request)

        if self.provider is None:
            investigation.status = "unavailable"
            investigation.error_message = (
                "No AI provider is configured. Set NEXUS_AI_PROVIDER and NEXUS_AI_API_KEY."
            )
            investigation.completed_at = datetime.now(timezone.utc)
            await self.session.commit()
            await self.session.refresh(investigation)
            return investigation

        investigation.status = "running"
        investigation.provider_name = self.provider.provider_name
        investigation.model_name = self.provider.model_name
        await self.session.flush()

        registry = ReadOnlyToolRegistry(
            session=self.session,
            workspace_id=investigation.workspace_id,
            project_id=investigation.project_id,
            settings=self.settings,
        )

        selected = select_tools_for_classification(investigation.classification)
        fenced_sections: list[str] = [fence_user_request(investigation.user_request)]
        tool_failures: list[str] = []

        for tool_name, args in selected:
            await self.session.refresh(investigation)
            if investigation.status == "cancelled":
                investigation.completed_at = datetime.now(timezone.utc)
                await self.session.commit()
                return investigation

            result = await registry.execute(tool_name, args)
            self.session.add(
                InvestigationToolCall(
                    workspace_id=investigation.workspace_id,
                    investigation_id=investigation.id,
                    tool_name=result.tool_name,
                    sanitized_args_json=result.sanitized_args,
                    status=result.status,
                    record_count=result.record_count,
                    evidence_summary=result.evidence_summary,
                    duration_ms=result.duration_ms,
                )
            )
            if result.status == "success":
                fenced_sections.append(
                    fence_infrastructure_data(tool_name, result.data, max_chars=3000)
                )
            else:
                tool_failures.append(f"{tool_name}: {result.evidence_summary}")

        await self.session.flush()

        # Check cancellation before invoking external LLM
        await self.session.refresh(investigation)
        if investigation.status == "cancelled":
            investigation.completed_at = datetime.now(timezone.utc)
            await self.session.commit()
            return investigation

        user_prompt = "\n\n".join(fenced_sections)[: self.settings.ai_max_context_chars]

        try:
            diagnosis = await self.provider.analyze(
                system_prompt=SYSTEM_INSTRUCTIONS,
                user_prompt=user_prompt,
            )
        except AIProviderTimeoutError as exc:
            investigation.status = "failed"
            investigation.error_message = str(exc)
            investigation.completed_at = datetime.now(timezone.utc)
            await self.session.commit()
            await self.session.refresh(investigation)
            return investigation
        except AIProviderError as exc:
            investigation.status = "failed"
            investigation.error_message = str(exc)[:500]
            investigation.completed_at = datetime.now(timezone.utc)
            await self.session.commit()
            await self.session.refresh(investigation)
            return investigation

        missing = list(diagnosis.missing_evidence)
        for fail in tool_failures:
            if fail not in missing:
                missing.append(fail)

        investigation.status = "completed"
        investigation.incident_summary = diagnosis.incident_summary
        investigation.affected_resources_json = diagnosis.affected_resources
        investigation.observations_json = diagnosis.observations
        investigation.hypotheses_json = diagnosis.hypotheses
        investigation.missing_evidence_json = missing
        investigation.confidence_level = diagnosis.confidence_level
        investigation.confidence_explanation = diagnosis.confidence_explanation
        investigation.recommended_next_steps_json = diagnosis.recommended_next_steps
        investigation.completed_at = datetime.now(timezone.utc)

        for obs in diagnosis.observations:
            self.session.add(
                InvestigationFinding(
                    workspace_id=investigation.workspace_id,
                    investigation_id=investigation.id,
                    finding_type="observation",
                    title="Confirmed Observation",
                    description=obs,
                    evidence_refs_json=[],
                )
            )

        for rc in diagnosis.probable_root_causes:
            self.session.add(
                InvestigationFinding(
                    workspace_id=investigation.workspace_id,
                    investigation_id=investigation.id,
                    finding_type="root_cause",
                    title=rc.title,
                    description=rc.description,
                    evidence_refs_json=rc.evidence_refs,
                )
            )

        # Create draft remediation proposals (approval_status="pending", never executed!)
        for prop in diagnosis.proposed_remediations:
            proposal = RemediationProposal(
                workspace_id=investigation.workspace_id,
                project_id=investigation.project_id,
                investigation_id=investigation.id,
                created_by=investigation.triggered_by,
                problem_summary=prop.problem_summary,
                affected_resource_json=prop.affected_resource,
                proposed_action=prop.proposed_action,
                parameters_json=prop.parameters,
                rationale=prop.rationale,
                expected_result=prop.expected_result,
                potential_risks=prop.potential_risks,
                required_permission=prop.required_permission,
                approval_status="pending",
            )
            self.session.add(proposal)
            await self.session.flush()
            self.session.add(
                ProposalAuditEvent(
                    workspace_id=investigation.workspace_id,
                    proposal_id=proposal.id,
                    actor_id=investigation.triggered_by,
                    action="created",
                    comment="Draft remediation proposal generated by AI investigation.",
                )
            )

        await self.session.commit()
        await self.session.refresh(investigation)
        return investigation
