"""Persist workflow run duration for the execution catalog."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260819_04"
down_revision: str | None = "20260819_03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("workflow_runs")}
    if "duration_ms" not in columns:
        op.add_column("workflow_runs", sa.Column("duration_ms", sa.Integer(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("workflow_runs")}
    if "duration_ms" in columns:
        op.drop_column("workflow_runs", "duration_ms")
