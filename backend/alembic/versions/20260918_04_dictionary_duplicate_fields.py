"""Allow repeated physical fields in legacy dictionary tables.

Revision ID: 20260918_04
Revises: 20260918_03
"""

from typing import Sequence, Union

from alembic import op


revision: str = "20260918_04"
down_revision: Union[str, None] = "20260918_03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(
        "uq_dictionary_fields_table_physical",
        "data_dictionary_fields",
        type_="unique",
    )
    op.create_index(
        "ix_dictionary_fields_table_physical",
        "data_dictionary_fields",
        ["table_ref", "physical_field"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_dictionary_fields_table_physical",
        table_name="data_dictionary_fields",
    )
    op.create_unique_constraint(
        "uq_dictionary_fields_table_physical",
        "data_dictionary_fields",
        ["table_ref", "physical_field"],
    )
