"""Persist Mission execution input for durable resume."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260817_06"
down_revision: str | None = "20260817_05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mission_runs",
        sa.Column("runtime_input_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.alter_column("mission_runs", "runtime_input_json", server_default=None)


def downgrade() -> None:
    op.drop_column("mission_runs", "runtime_input_json")
