import hashlib
import hmac
import json
import uuid

from app.modules.ai_agent.models import RemediationProposal
from app.modules.approvals.models import ApprovalRequest


def build_proposal_snapshot(
    proposal: RemediationProposal,
    incident_id: uuid.UUID | None = None,
) -> dict:
    """Build a deterministic, secret-free governance snapshot of a remediation proposal."""
    return {
        "proposal_id": str(proposal.id),
        "workspace_id": str(proposal.workspace_id),
        "project_id": str(proposal.project_id),
        "investigation_id": str(proposal.investigation_id) if proposal.investigation_id else None,
        "incident_id": str(incident_id) if incident_id else None,
        "problem_summary": proposal.problem_summary,
        "affected_resource": proposal.affected_resource_json or {},
        "proposed_action": proposal.proposed_action,
        "parameters": proposal.parameters_json or {},
        "rationale": proposal.rationale,
        "expected_result": proposal.expected_result,
        "potential_risks": proposal.potential_risks,
        "required_permission": proposal.required_permission,
    }


def compute_snapshot_sha256(snapshot: dict) -> str:
    """Compute a deterministic SHA-256 hex digest over canonical JSON."""
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_proposal_snapshot(
    approval: ApprovalRequest,
    current_proposal: RemediationProposal | None,
) -> tuple[bool, str | None]:
    """Verify stored snapshot integrity and detect drift against the live proposal (fail-closed)."""
    if not isinstance(approval.proposal_snapshot_json, dict) or not approval.proposal_snapshot_json:
        return (
            False,
            "Approval snapshot is missing or malformed; integrity verification failed.",
        )

    if not isinstance(approval.snapshot_sha256, str) or len(approval.snapshot_sha256) != 64:
        return (
            False,
            "Approval snapshot SHA-256 hash is missing or malformed.",
        )

    computed = compute_snapshot_sha256(approval.proposal_snapshot_json)
    if not hmac.compare_digest(computed, approval.snapshot_sha256):
        return (
            False,
            "Approval snapshot SHA-256 verification failed; snapshot integrity cannot be trusted.",
        )

    if current_proposal is None:
        return (
            False,
            "Underlying remediation proposal is missing; cannot verify snapshot integrity.",
        )

    raw_incident = approval.proposal_snapshot_json.get("incident_id")
    snap_incident_id = uuid.UUID(raw_incident) if raw_incident else None
    expected_snapshot = build_proposal_snapshot(current_proposal, snap_incident_id)
    expected_hash = compute_snapshot_sha256(expected_snapshot)
    if not hmac.compare_digest(expected_hash, approval.snapshot_sha256):
        return (
            False,
            "Underlying remediation proposal changed after submission; "
            "a new approval request is required.",
        )

    return True, None
