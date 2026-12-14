"""Create Phase 10 execution_jobs and execution_audit_events tables.

Revision ID: 0010_executions
Revises: 0009_phase9_security_hardening
Create Date: 2026-12-11
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0010_executions"
down_revision: Union[str, Sequence[str], None] = "0009_phase9_security_hardening"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "execution_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("approval_request_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("decision_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("proposal_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("incident_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("initiated_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("action_name", sa.String(length=80), nullable=False),
        sa.Column("resource_type", sa.String(length=40), nullable=False),
        sa.Column("validated_parameters_json", sa.JSON(), nullable=False),
        sa.Column("snapshot_sha256", sa.String(length=64), nullable=False),
        sa.Column("adapter_mode", sa.String(length=24), nullable=False, server_default="mock"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("result_summary", sa.Text(), nullable=True),
        sa.Column(
            "verification_status", sa.String(length=24), nullable=False, server_default="pending"
        ),
        sa.Column("verification_details_json", sa.JSON(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["approval_request_id"], ["approval_requests.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["decision_id"], ["approval_decisions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["incident_id"], ["incidents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["initiated_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["proposal_id"], ["remediation_proposals.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("approval_request_id", name="uq_execution_job_single_approval"),
        sa.UniqueConstraint(
            "project_id", "idempotency_key", name="uq_execution_job_project_idempotency"
        ),
    )
    op.create_index("ix_execution_jobs_workspace_id", "execution_jobs", ["workspace_id"])
    op.create_index("ix_execution_jobs_project_id", "execution_jobs", ["project_id"])
    op.create_index(
        "ix_execution_jobs_approval_request_id", "execution_jobs", ["approval_request_id"]
    )
    op.create_index("ix_execution_jobs_decision_id", "execution_jobs", ["decision_id"])
    op.create_index("ix_execution_jobs_proposal_id", "execution_jobs", ["proposal_id"])
    op.create_index("ix_execution_jobs_incident_id", "execution_jobs", ["incident_id"])
    op.create_index("ix_execution_jobs_initiated_by", "execution_jobs", ["initiated_by"])
    op.create_index("ix_execution_jobs_action_name", "execution_jobs", ["action_name"])
    op.create_index("ix_execution_jobs_status", "execution_jobs", ["status"])

    op.create_table(
        "execution_audit_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("execution_job_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("actor_type", sa.String(length=24), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["execution_job_id"], ["execution_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_execution_audit_events_workspace_id", "execution_audit_events", ["workspace_id"]
    )
    op.create_index(
        "ix_execution_audit_events_project_id", "execution_audit_events", ["project_id"]
    )
    op.create_index(
        "ix_execution_audit_events_execution_job_id",
        "execution_audit_events",
        ["execution_job_id"],
    )
    op.create_index(
        "ix_execution_audit_events_created_at", "execution_audit_events", ["created_at"]
    )


def downgrade() -> None:
    op.drop_table("execution_audit_events")
    op.drop_table("execution_jobs")
