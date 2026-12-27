"""Persist redacted natural-language workflow planning decisions."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260913_01"
down_revision: str | None = "20260912_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("workflow_planning_audits"):
        return
    op.create_table(
        "workflow_planning_audits",
        sa.Column("id", sa.String(96), primary_key=True),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("conversation_id", sa.String(64), nullable=True),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False),
        sa.Column("selected_layer_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("preferred_workflow_id", sa.String(64), nullable=True),
        sa.Column("selected_workflow_id", sa.String(64), nullable=True),
        sa.Column("selected_workflow_version", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("source", sa.String(32), nullable=True),
        sa.Column("planning_engine", sa.String(64), nullable=False, server_default=""),
        sa.Column("repair_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("candidates_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("workflow_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("validation_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("missing_inputs_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    )
    op.create_index(
        "ix_workflow_planning_audits_project_id",
        "workflow_planning_audits",
        ["project_id"],
    )
    op.create_index(
        "ix_workflow_planning_audits_conversation_id",
        "workflow_planning_audits",
        ["conversation_id"],
    )
    op.create_index(
        "ix_workflow_planning_audits_user_id", "workflow_planning_audits", ["user_id"]
    )
    op.create_index(
        "ix_workflow_planning_audits_status", "workflow_planning_audits", ["status"]
    )
    op.create_index(
        "ix_workflow_planning_audits_created_at", "workflow_planning_audits", ["created_at"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("workflow_planning_audits"):
        return
    op.drop_table("workflow_planning_audits")
