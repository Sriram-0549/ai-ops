"""Create Phase 6 log_entries, kubernetes_event_records, and log_collection_statuses tables.

Revision ID: 0005_logs_and_events
Revises: 0004_monitoring
Create Date: 2026-12-11
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_logs_and_events"
down_revision: Union[str, Sequence[str], None] = "0004_monitoring"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "log_entries",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("connector_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="kubernetes"),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="INFO"),
        sa.Column("namespace", sa.String(length=63), nullable=False, server_default=""),
        sa.Column("pod_name", sa.String(length=253), nullable=True),
        sa.Column("container_name", sa.String(length=128), nullable=True),
        sa.Column("resource_kind", sa.String(length=32), nullable=True),
        sa.Column("resource_name", sa.String(length=253), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("attributes_json", sa.JSON(), nullable=False),
        sa.Column("is_untrusted", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.ForeignKeyConstraint(["connector_id"], ["connectors.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "fingerprint", name="uq_log_entries_proj_fingerprint"),
    )
    op.create_index("ix_log_entries_workspace_id", "log_entries", ["workspace_id"])
    op.create_index("ix_log_entries_project_id", "log_entries", ["project_id"])
    op.create_index("ix_log_entries_connector_id", "log_entries", ["connector_id"])
    op.create_index("ix_log_entries_timestamp", "log_entries", ["timestamp"])
    op.create_index("ix_log_entries_source", "log_entries", ["source"])
    op.create_index("ix_log_entries_severity", "log_entries", ["severity"])
    op.create_index("ix_log_entries_namespace", "log_entries", ["namespace"])
    op.create_index("ix_log_entries_pod_name", "log_entries", ["pod_name"])
    op.create_index("ix_log_entries_resource_name", "log_entries", ["resource_name"])
    op.create_index("ix_log_entries_correlation_id", "log_entries", ["correlation_id"])

    op.create_table(
        "kubernetes_event_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("connector_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=24), nullable=False, server_default="Normal"),
        sa.Column("reason", sa.String(length=120), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("namespace", sa.String(length=63), nullable=False, server_default=""),
        sa.Column("involved_kind", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("involved_name", sa.String(length=253), nullable=False, server_default=""),
        sa.Column("source_component", sa.String(length=120), nullable=True),
        sa.Column("count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("first_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["connector_id"], ["connectors.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "fingerprint", name="uq_k8s_events_proj_fingerprint"),
    )
    op.create_index("ix_kubernetes_event_records_workspace_id", "kubernetes_event_records", ["workspace_id"])
    op.create_index("ix_kubernetes_event_records_project_id", "kubernetes_event_records", ["project_id"])
    op.create_index("ix_kubernetes_event_records_connector_id", "kubernetes_event_records", ["connector_id"])
    op.create_index("ix_kubernetes_event_records_event_type", "kubernetes_event_records", ["event_type"])
    op.create_index("ix_kubernetes_event_records_reason", "kubernetes_event_records", ["reason"])
    op.create_index("ix_kubernetes_event_records_namespace", "kubernetes_event_records", ["namespace"])
    op.create_index("ix_kubernetes_event_records_involved_kind", "kubernetes_event_records", ["involved_kind"])
    op.create_index("ix_kubernetes_event_records_involved_name", "kubernetes_event_records", ["involved_name"])
    op.create_index("ix_kubernetes_event_records_last_observed_at", "kubernetes_event_records", ["last_observed_at"])

    op.create_table(
        "log_collection_statuses",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("connector_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="kubernetes"),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("status_reason", sa.String(length=500), nullable=True),
        sa.Column("logs_ingested", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("events_ingested", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicates_skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("errors_json", sa.JSON(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["connector_id"], ["connectors.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_log_collection_statuses_workspace_id", "log_collection_statuses", ["workspace_id"])
    op.create_index("ix_log_collection_statuses_project_id", "log_collection_statuses", ["project_id"])
    op.create_index("ix_log_collection_statuses_connector_id", "log_collection_statuses", ["connector_id"])
    op.create_index("ix_log_collection_statuses_collected_at", "log_collection_statuses", ["collected_at"])


def downgrade() -> None:
    op.drop_table("log_collection_statuses")
    op.drop_table("kubernetes_event_records")
    op.drop_table("log_entries")
