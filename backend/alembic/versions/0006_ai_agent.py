"""Create Phase 7 AI investigations, tool calls, findings, and remediation proposal tables.

Revision ID: 0006_ai_agent
Revises: 0005_logs_and_events
Create Date: 2026-12-11
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_ai_agent"
down_revision: Union[str, Sequence[str], None] = "0005_logs_and_events"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ai_investigations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("triggered_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_request", sa.Text(), nullable=False),
        sa.Column("classification", sa.String(length=64), nullable=False, server_default="general"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
        sa.Column("provider_name", sa.String(length=64), nullable=True),
        sa.Column("model_name", sa.String(length=120), nullable=True),
        sa.Column("incident_summary", sa.Text(), nullable=True),
        sa.Column("affected_resources_json", sa.JSON(), nullable=False),
        sa.Column("observations_json", sa.JSON(), nullable=False),
        sa.Column("hypotheses_json", sa.JSON(), nullable=False),
        sa.Column("missing_evidence_json", sa.JSON(), nullable=False),
        sa.Column("confidence_level", sa.String(length=24), nullable=True),
        sa.Column("confidence_explanation", sa.Text(), nullable=True),
        sa.Column("recommended_next_steps_json", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["triggered_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_investigations_workspace_id", "ai_investigations", ["workspace_id"])
    op.create_index("ix_ai_investigations_project_id", "ai_investigations", ["project_id"])
    op.create_index("ix_ai_investigations_status", "ai_investigations", ["status"])

    op.create_table(
        "investigation_tool_calls",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("investigation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("tool_name", sa.String(length=80), nullable=False),
        sa.Column("sanitized_args_json", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("record_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("evidence_summary", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["investigation_id"], ["ai_investigations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_investigation_tool_calls_workspace_id", "investigation_tool_calls", ["workspace_id"])
    op.create_index("ix_investigation_tool_calls_investigation_id", "investigation_tool_calls", ["investigation_id"])

    op.create_table(
        "investigation_findings",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("investigation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("finding_type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("evidence_refs_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["investigation_id"], ["ai_investigations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_investigation_findings_workspace_id", "investigation_findings", ["workspace_id"])
    op.create_index("ix_investigation_findings_investigation_id", "investigation_findings", ["investigation_id"])

    op.create_table(
        "remediation_proposals",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("investigation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("problem_summary", sa.String(length=500), nullable=False),
        sa.Column("affected_resource_json", sa.JSON(), nullable=False),
        sa.Column("proposed_action", sa.String(length=80), nullable=False),
        sa.Column("parameters_json", sa.JSON(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("expected_result", sa.String(length=500), nullable=False),
        sa.Column("potential_risks", sa.String(length=500), nullable=False),
        sa.Column("required_permission", sa.String(length=80), nullable=False),
        sa.Column("approval_status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("decided_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_comment", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["decided_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["investigation_id"], ["ai_investigations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_remediation_proposals_workspace_id", "remediation_proposals", ["workspace_id"])
    op.create_index("ix_remediation_proposals_project_id", "remediation_proposals", ["project_id"])
    op.create_index("ix_remediation_proposals_investigation_id", "remediation_proposals", ["investigation_id"])
    op.create_index("ix_remediation_proposals_approval_status", "remediation_proposals", ["approval_status"])

    op.create_table(
        "proposal_audit_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("proposal_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("actor_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("comment", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["proposal_id"], ["remediation_proposals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_proposal_audit_events_workspace_id", "proposal_audit_events", ["workspace_id"])
    op.create_index("ix_proposal_audit_events_proposal_id", "proposal_audit_events", ["proposal_id"])
    op.create_index("ix_proposal_audit_events_created_at", "proposal_audit_events", ["created_at"])


def downgrade() -> None:
    op.drop_table("proposal_audit_events")
    op.drop_table("remediation_proposals")
    op.drop_table("investigation_findings")
    op.drop_table("investigation_tool_calls")
    op.drop_table("ai_investigations")
