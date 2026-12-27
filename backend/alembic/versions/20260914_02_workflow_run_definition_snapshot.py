"""Persist the frozen definition used by every workflow run."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260914_02"
down_revision: str | None = "20260914_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("workflow_runs"):
        return
    columns = {item["name"] for item in sa.inspect(bind).get_columns("workflow_runs")}
    if "definition_json" not in columns:
        op.add_column(
            "workflow_runs",
            sa.Column("definition_json", sa.JSON(), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("workflow_runs"):
        return
    columns = {item["name"] for item in sa.inspect(bind).get_columns("workflow_runs")}
    if "definition_json" in columns:
        op.drop_column("workflow_runs", "definition_json")
