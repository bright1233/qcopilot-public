"""Stage 9 Mission audit events.

Revision ID: 20260817_05
Revises: 20260817_04
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260817_05"
down_revision: str | None = "20260817_04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mission_audit_events",
        sa.Column("id", sa.String(length=96), primary_key=True),
        sa.Column("mission_run_id", sa.String(length=96), nullable=False),
        sa.Column("event_type", sa.String(length=96), nullable=False),
        sa.Column("actor_id", sa.String(length=96), nullable=True),
        sa.Column("task_id", sa.String(length=96), nullable=True),
        sa.Column("conversation_id", sa.String(length=96), nullable=True),
        sa.Column("step_run_id", sa.String(length=96), nullable=True),
        sa.Column("delegation_id", sa.String(length=96), nullable=True),
        sa.Column("data_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["mission_run_id"], ["mission_runs.id"]),
    )
    op.create_index(
        "ix_mission_audit_events_mission_run_id", "mission_audit_events", ["mission_run_id"]
    )
    op.create_index("ix_mission_audit_events_event_type", "mission_audit_events", ["event_type"])
    op.create_index("ix_mission_audit_events_actor_id", "mission_audit_events", ["actor_id"])
    op.create_index("ix_mission_audit_events_task_id", "mission_audit_events", ["task_id"])
    op.create_index(
        "ix_mission_audit_events_conversation_id", "mission_audit_events", ["conversation_id"]
    )
    op.create_index("ix_mission_audit_events_step_run_id", "mission_audit_events", ["step_run_id"])
    op.create_index(
        "ix_mission_audit_events_delegation_id", "mission_audit_events", ["delegation_id"]
    )
    op.create_index(
        "ix_mission_audit_run_created", "mission_audit_events", ["mission_run_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_mission_audit_run_created", table_name="mission_audit_events")
    op.drop_index("ix_mission_audit_events_delegation_id", table_name="mission_audit_events")
    op.drop_index("ix_mission_audit_events_step_run_id", table_name="mission_audit_events")
    op.drop_index("ix_mission_audit_events_conversation_id", table_name="mission_audit_events")
    op.drop_index("ix_mission_audit_events_task_id", table_name="mission_audit_events")
    op.drop_index("ix_mission_audit_events_actor_id", table_name="mission_audit_events")
    op.drop_index("ix_mission_audit_events_event_type", table_name="mission_audit_events")
    op.drop_index("ix_mission_audit_events_mission_run_id", table_name="mission_audit_events")
    op.drop_table("mission_audit_events")
