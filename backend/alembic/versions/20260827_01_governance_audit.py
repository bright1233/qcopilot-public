"""Persist redacted governance operation audit events."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260827_01"
down_revision: str | None = "20260819_04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("governance_audit_events"):
        return
    op.create_table(
        "governance_audit_events",
        sa.Column("id", sa.String(96), primary_key=True),
        sa.Column("actor_user_id", sa.String(64), nullable=False),
        sa.Column("action", sa.String(96), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(96), nullable=False),
        sa.Column("changes_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_governance_audit_events_actor_user_id", "governance_audit_events", ["actor_user_id"])
    op.create_index("ix_governance_audit_events_action", "governance_audit_events", ["action"])
    op.create_index("ix_governance_audit_events_entity_type", "governance_audit_events", ["entity_type"])
    op.create_index("ix_governance_audit_events_entity_id", "governance_audit_events", ["entity_id"])
    op.create_index("ix_governance_audit_events_created_at", "governance_audit_events", ["created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("governance_audit_events"):
        return
    op.drop_table("governance_audit_events")
