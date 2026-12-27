"""Add algorithm scenario classification for reusable GIS capabilities."""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260912_02"
down_revision: str | None = "20260912_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "algorithms",
        sa.Column("scenario_tags", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )


def downgrade() -> None:
    op.drop_column("algorithms", "scenario_tags")
