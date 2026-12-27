"""Persist editable workflow drafts independently from saved versions."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260907_01"
down_revision: str | None = "20260906_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("workflow_drafts"):
        return
    op.create_table(
        "workflow_drafts",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=64), nullable=False),
        sa.Column("workflow_id", sa.String(length=64), nullable=True),
        sa.Column("conversation_id", sa.String(length=64), nullable=True),
        sa.Column("task_id", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False, server_default="新建工作流"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("definition_json", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="editing"),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, columns in (
        ("ix_workflow_drafts_project", ["project_id"]),
        ("ix_workflow_drafts_workflow", ["workflow_id"]),
        ("ix_workflow_drafts_conversation", ["conversation_id"]),
        ("ix_workflow_drafts_task", ["task_id"]),
        ("ix_workflow_drafts_status", ["status"]),
        ("ix_workflow_drafts_creator", ["created_by"]),
    ):
        op.create_index(name, "workflow_drafts", columns)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("workflow_drafts"):
        return
    for name in (
        "ix_workflow_drafts_creator",
        "ix_workflow_drafts_status",
        "ix_workflow_drafts_task",
        "ix_workflow_drafts_conversation",
        "ix_workflow_drafts_workflow",
        "ix_workflow_drafts_project",
    ):
        op.drop_index(name, table_name="workflow_drafts")
    op.drop_table("workflow_drafts")
