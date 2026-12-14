"""Create Phase 11 audit_records, notification_records, and workspace_configurations tables.

Revision ID: 0011_audit_notifications_admin
Revises: 0010_executions
Create Date: 2026-12-11
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0011_audit_notifications_admin"
down_revision: Union[str, Sequence[str], None] = "0010_executions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "audit_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("actor_type", sa.String(length=24), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=True),
        sa.Column("target_type", sa.String(length=40), nullable=True),
        sa.Column("target_id", sa.String(length=64), nullable=True),
        sa.Column("outcome", sa.String(length=24), nullable=False, server_default="success"),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_records_workspace_id", "audit_records", ["workspace_id"])
    op.create_index("ix_audit_records_project_id", "audit_records", ["project_id"])
    op.create_index("ix_audit_records_category", "audit_records", ["category"])
    op.create_index("ix_audit_records_event_type", "audit_records", ["event_type"])
    op.create_index("ix_audit_records_actor_id", "audit_records", ["actor_id"])
    op.create_index("ix_audit_records_outcome", "audit_records", ["outcome"])
    op.create_index("ix_audit_records_created_at", "audit_records", ["created_at"])

    op.create_table(
        "notification_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("recipient_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("notification_type", sa.String(length=32), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="info"),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(length=40), nullable=True),
        sa.Column("source_id", sa.String(length=64), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["recipient_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_notification_records_workspace_id", "notification_records", ["workspace_id"]
    )
    op.create_index("ix_notification_records_project_id", "notification_records", ["project_id"])
    op.create_index(
        "ix_notification_records_recipient_user_id",
        "notification_records",
        ["recipient_user_id"],
    )
    op.create_index(
        "ix_notification_records_notification_type",
        "notification_records",
        ["notification_type"],
    )
    op.create_index("ix_notification_records_is_read", "notification_records", ["is_read"])
    op.create_index("ix_notification_records_created_at", "notification_records", ["created_at"])

    op.create_table(
        "workspace_configurations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("approval_ttl_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("prevent_self_approval", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("incident_auto_create", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("incident_auto_resolve", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notify_on_incident", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notify_on_approval", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("audit_retention_days", sa.Integer(), nullable=False, server_default="90"),
        sa.Column("updated_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id"),
    )
    op.create_index(
        "ix_workspace_configurations_workspace_id",
        "workspace_configurations",
        ["workspace_id"],
    )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE TRIGGER trg_audit_records_immutable
            BEFORE UPDATE OR DELETE ON audit_records
            FOR EACH ROW EXECUTE FUNCTION nexus_prevent_append_only_mutation();
            """
        )
        op.execute(
            """
            CREATE TRIGGER trg_execution_audit_events_immutable
            BEFORE UPDATE OR DELETE ON execution_audit_events
            FOR EACH ROW EXECUTE FUNCTION nexus_prevent_append_only_mutation();
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_execution_audit_events_immutable "
            "ON execution_audit_events;"
        )
        op.execute("DROP TRIGGER IF EXISTS trg_audit_records_immutable ON audit_records;")

    op.drop_table("workspace_configurations")
    op.drop_table("notification_records")
    op.drop_table("audit_records")
