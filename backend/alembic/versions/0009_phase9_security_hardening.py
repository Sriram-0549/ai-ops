"""Harden Phase 9 approval decision uniqueness and PostgreSQL immutability triggers.

Revision ID: 0009_phase9_security_hardening
Revises: 0008_approvals
Create Date: 2026-12-11
"""

from typing import Sequence, Union

from alembic import op

revision: str = "0009_phase9_security_hardening"
down_revision: Union[str, Sequence[str], None] = "0008_approvals"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("approval_decisions") as batch_op:
        batch_op.create_unique_constraint(
            "uq_approval_decision_single_request",
            ["approval_request_id"],
        )

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            """
            CREATE OR REPLACE FUNCTION nexus_prevent_append_only_mutation()
            RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'Table % is append-only and immutable', TG_TABLE_NAME;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        op.execute(
            """
            CREATE TRIGGER trg_approval_decisions_immutable
            BEFORE UPDATE OR DELETE ON approval_decisions
            FOR EACH ROW EXECUTE FUNCTION nexus_prevent_append_only_mutation();
            """
        )
        op.execute(
            """
            CREATE TRIGGER trg_approval_history_events_immutable
            BEFORE UPDATE OR DELETE ON approval_history_events
            FOR EACH ROW EXECUTE FUNCTION nexus_prevent_append_only_mutation();
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_approval_history_events_immutable "
            "ON approval_history_events;"
        )
        op.execute(
            "DROP TRIGGER IF EXISTS trg_approval_decisions_immutable ON approval_decisions;"
        )
        op.execute("DROP FUNCTION IF EXISTS nexus_prevent_append_only_mutation();")

    with op.batch_alter_table("approval_decisions") as batch_op:
        batch_op.drop_constraint("uq_approval_decision_single_request", type_="unique")
