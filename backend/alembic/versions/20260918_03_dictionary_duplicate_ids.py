"""Permit repeated source table IDs in legacy dictionary variants."""

from collections.abc import Sequence

from alembic import op


revision: str = "20260918_03"
down_revision: str | None = "20260918_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        "uq_dictionary_tables_version_table_id",
        "data_dictionary_tables",
        type_="unique",
    )


def downgrade() -> None:
    op.create_unique_constraint(
        "uq_dictionary_tables_version_table_id",
        "data_dictionary_tables",
        ["source_version", "table_id"],
    )
