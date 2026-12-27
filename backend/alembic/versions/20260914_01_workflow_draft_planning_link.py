"""Link editable workflow drafts to their planning audit."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260914_01"
down_revision: str | None = "20260913_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("workflow_drafts"):
        return
    columns = {item["name"] for item in inspector.get_columns("workflow_drafts")}
    if "planning_audit_id" not in columns:
        op.add_column(
            "workflow_drafts",
            sa.Column("planning_audit_id", sa.String(96), nullable=True),
        )
    indexes = {item["name"] for item in inspector.get_indexes("workflow_drafts")}
    if "ix_workflow_drafts_planning_audit_id" not in indexes:
        op.create_index(
            "ix_workflow_drafts_planning_audit_id",
            "workflow_drafts",
            ["planning_audit_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("workflow_drafts"):
        return
    indexes = {item["name"] for item in inspector.get_indexes("workflow_drafts")}
    if "ix_workflow_drafts_planning_audit_id" in indexes:
        op.drop_index("ix_workflow_drafts_planning_audit_id", table_name="workflow_drafts")
    columns = {item["name"] for item in inspector.get_columns("workflow_drafts")}
    if "planning_audit_id" in columns:
        op.drop_column("workflow_drafts", "planning_audit_id")
