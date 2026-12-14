"""Create Phase 5 monitoring, inventory, metrics, and alert tables.

Revision ID: 0004_monitoring
Revises: 0003_connectors
Create Date: 2026-12-11
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_monitoring"
down_revision: Union[str, Sequence[str], None] = "0003_connectors"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "infrastructure_resources",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("connector_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("runtime", sa.String(length=24), nullable=False, server_default="kubernetes"),
        sa.Column("resource_kind", sa.String(length=32), nullable=False),
        sa.Column("namespace", sa.String(length=63), nullable=False, server_default=""),
        sa.Column("name", sa.String(length=253), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("is_ready", sa.Boolean(), nullable=True),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("restart_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("details_json", sa.JSON(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_successful_update_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["connector_id"], ["connectors.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id",
            "connector_id",
            "resource_kind",
            "namespace",
            "name",
            name="uq_infra_resource_identity",
        ),
    )
    op.create_index("ix_infrastructure_resources_workspace_id", "infrastructure_resources", ["workspace_id"])
    op.create_index("ix_infrastructure_resources_project_id", "infrastructure_resources", ["project_id"])
    op.create_index("ix_infrastructure_resources_connector_id", "infrastructure_resources", ["connector_id"])
    op.create_index("ix_infrastructure_resources_resource_kind", "infrastructure_resources", ["resource_kind"])
    op.create_index("ix_infrastructure_resources_namespace", "infrastructure_resources", ["namespace"])
    op.create_index("ix_infrastructure_resources_status", "infrastructure_resources", ["status"])
    op.create_index("ix_infrastructure_resources_is_deleted", "infrastructure_resources", ["is_deleted"])

    op.create_table(
        "resource_inventory_history",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("resource_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("previous_status", sa.String(length=32), nullable=True),
        sa.Column("new_status", sa.String(length=32), nullable=False),
        sa.Column("change_type", sa.String(length=32), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=False),
        sa.Column("snapshot_json", sa.JSON(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resource_id"], ["infrastructure_resources.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_resource_inventory_history_workspace_id", "resource_inventory_history", ["workspace_id"])
    op.create_index("ix_resource_inventory_history_project_id", "resource_inventory_history", ["project_id"])
    op.create_index("ix_resource_inventory_history_resource_id", "resource_inventory_history", ["resource_id"])
    op.create_index("ix_resource_inventory_history_recorded_at", "resource_inventory_history", ["recorded_at"])

    op.create_table(
        "monitoring_collection_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("connector_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="kubernetes"),
        sa.Column("discovery_status", sa.String(length=24), nullable=False),
        sa.Column("status_reason", sa.String(length=500), nullable=True),
        sa.Column("resource_counts_json", sa.JSON(), nullable=False),
        sa.Column("errors_json", sa.JSON(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["connector_id"], ["connectors.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_monitoring_collection_records_workspace_id", "monitoring_collection_records", ["workspace_id"])
    op.create_index("ix_monitoring_collection_records_project_id", "monitoring_collection_records", ["project_id"])
    op.create_index("ix_monitoring_collection_records_connector_id", "monitoring_collection_records", ["connector_id"])
    op.create_index("ix_monitoring_collection_records_collected_at", "monitoring_collection_records", ["collected_at"])

    op.create_table(
        "monitoring_metrics",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="prometheus"),
        sa.Column("metric_name", sa.String(length=80), nullable=False),
        sa.Column("resource_kind", sa.String(length=32), nullable=True),
        sa.Column("resource_name", sa.String(length=253), nullable=True),
        sa.Column("namespace", sa.String(length=63), nullable=False, server_default=""),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=24), nullable=False, server_default="percent"),
        sa.Column("labels_json", sa.JSON(), nullable=False),
        sa.Column("metric_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_monitoring_metrics_workspace_id", "monitoring_metrics", ["workspace_id"])
    op.create_index("ix_monitoring_metrics_project_id", "monitoring_metrics", ["project_id"])
    op.create_index("ix_monitoring_metrics_metric_name", "monitoring_metrics", ["metric_name"])
    op.create_index("ix_monitoring_metrics_metric_timestamp", "monitoring_metrics", ["metric_timestamp"])

    op.create_table(
        "alert_rules",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("condition_type", sa.String(length=48), nullable=False),
        sa.Column("threshold_value", sa.Float(), nullable=True),
        sa.Column("severity", sa.String(length=24), nullable=False, server_default="warning"),
        sa.Column("namespace", sa.String(length=63), nullable=True),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_alert_rules_workspace_id", "alert_rules", ["workspace_id"])
    op.create_index("ix_alert_rules_project_id", "alert_rules", ["project_id"])

    op.create_table(
        "alert_instances",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("rule_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("resource_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("fingerprint", sa.String(length=255), nullable=False),
        sa.Column("severity", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="firing"),
        sa.Column("condition_summary", sa.String(length=500), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resource_id"], ["infrastructure_resources.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["rule_id"], ["alert_rules.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_alert_instances_workspace_id", "alert_instances", ["workspace_id"])
    op.create_index("ix_alert_instances_project_id", "alert_instances", ["project_id"])
    op.create_index("ix_alert_instances_rule_id", "alert_instances", ["rule_id"])
    op.create_index("ix_alert_instances_fingerprint", "alert_instances", ["fingerprint"])
    op.create_index("ix_alert_instances_status", "alert_instances", ["status"])
    op.create_index("ix_alert_instances_created_at", "alert_instances", ["created_at"])


def downgrade() -> None:
    op.drop_table("alert_instances")
    op.drop_table("alert_rules")
    op.drop_table("monitoring_metrics")
    op.drop_table("monitoring_collection_records")
    op.drop_table("resource_inventory_history")
    op.drop_table("infrastructure_resources")
