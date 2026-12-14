"""Create connectors, connector_tokens, and connector_events tables.

Revision ID: 0003_connectors
Revises: 0002_rbac_workspaces_projects
Create Date: 2026-12-11
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_connectors"
down_revision: Union[str, Sequence[str], None] = "0002_rbac_workspaces_projects"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "connectors",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("connector_type", sa.String(length=24), nullable=False),
        sa.Column("allowed_namespaces", sa.JSON(), nullable=False),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("agent_version", sa.String(length=40), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_ip", sa.String(length=64), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "name", name="uq_connectors_project_name"),
    )
    op.create_index("ix_connectors_workspace_id", "connectors", ["workspace_id"], unique=False)
    op.create_index("ix_connectors_project_id", "connectors", ["project_id"], unique=False)
    op.create_index("ix_connectors_status", "connectors", ["status"], unique=False)

    op.create_table(
        "connector_tokens",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("connector_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("token_type", sa.String(length=24), nullable=False),
        sa.Column("token_prefix", sa.String(length=24), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["connector_id"], ["connectors.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["revoked_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_connector_tokens_workspace_id", "connector_tokens", ["workspace_id"], unique=False)
    op.create_index("ix_connector_tokens_connector_id", "connector_tokens", ["connector_id"], unique=False)
    op.create_index("ix_connector_tokens_token_hash", "connector_tokens", ["token_hash"], unique=True)

    op.create_table(
        "connector_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("connector_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("actor_type", sa.String(length=24), nullable=False),
        sa.Column("actor_id", sa.String(length=64), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("message", sa.String(length=500), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["connector_id"], ["connectors.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_connector_events_workspace_id", "connector_events", ["workspace_id"], unique=False)
    op.create_index("ix_connector_events_project_id", "connector_events", ["project_id"], unique=False)
    op.create_index("ix_connector_events_connector_id", "connector_events", ["connector_id"], unique=False)
    op.create_index("ix_connector_events_created_at", "connector_events", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_connector_events_created_at", table_name="connector_events")
    op.drop_index("ix_connector_events_connector_id", table_name="connector_events")
    op.drop_index("ix_connector_events_project_id", table_name="connector_events")
    op.drop_index("ix_connector_events_workspace_id", table_name="connector_events")
    op.drop_table("connector_events")

    op.drop_index("ix_connector_tokens_token_hash", table_name="connector_tokens")
    op.drop_index("ix_connector_tokens_connector_id", table_name="connector_tokens")
    op.drop_index("ix_connector_tokens_workspace_id", table_name="connector_tokens")
    op.drop_table("connector_tokens")

    op.drop_index("ix_connectors_status", table_name="connectors")
    op.drop_index("ix_connectors_project_id", table_name="connectors")
    op.drop_index("ix_connectors_workspace_id", table_name="connectors")
    op.drop_table("connectors")
