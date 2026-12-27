"""Allow dictionary aliases to share a physical table name."""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260918_02"
down_revision: str | None = "20260918_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "uq_dictionary_tables_version_physical",
        "data_dictionary_tables",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_dictionary_tables_version_table_id",
        "data_dictionary_tables",
        ["source_version", "table_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_dictionary_tables_version_table_id",
        "data_dictionary_tables",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_dictionary_tables_version_physical",
        "data_dictionary_tables",
        ["source_version", "physical_table"],
    )
