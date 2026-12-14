"""Create Phase 15 secret_entries table for encrypted Secrets Vault.

Revision ID: 0012_secrets_vault
Revises: 0011_audit_notifications_admin
Create Date: 2026-12-13
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0012_secrets_vault"
down_revision: Union[str, Sequence[str], None] = "0011_audit_notifications_admin"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "secret_entries",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("workspace_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("scope", sa.String(length=24), nullable=False, server_default="workspace"),
        sa.Column("description", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("encrypted_value", sa.LargeBinary(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(length=12), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("masked_hint", sa.String(length=32), nullable=False, server_default="****"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("updated_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("revoked_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_accessed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["revoked_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "workspace_id",
            "project_id",
            "name",
            name="uq_secret_entries_ws_proj_name",
        ),
    )
    op.create_index("ix_secret_entries_workspace_id", "secret_entries", ["workspace_id"])
    op.create_index("ix_secret_entries_project_id", "secret_entries", ["project_id"])
    op.create_index("ix_secret_entries_name", "secret_entries", ["name"])
    op.create_index("ix_secret_entries_status", "secret_entries", ["status"])


def downgrade() -> None:
    op.drop_table("secret_entries")
