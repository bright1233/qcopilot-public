"""Add structured company dictionary and spatial region catalog."""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260918_01"
down_revision: str | None = "20260915_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "data_dictionary_tables",
        sa.Column("id", sa.String(length=96), primary_key=True),
        sa.Column("source_version", sa.String(length=64), nullable=False),
        sa.Column("table_id", sa.String(length=64), nullable=False),
        sa.Column("module_id", sa.String(length=64), nullable=True),
        sa.Column("table_name", sa.String(length=255), nullable=False),
        sa.Column("physical_table", sa.String(length=255), nullable=False),
        sa.Column("data_types_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("semantics_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column(
            "user_questions_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")
        ),
        sa.Column("source_path", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="published"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "source_version", "physical_table", name="uq_dictionary_tables_version_physical"
        ),
    )
    op.create_index(
        "ix_dictionary_tables_source_version",
        "data_dictionary_tables",
        ["source_version"],
    )
    op.create_index("ix_dictionary_tables_table_id", "data_dictionary_tables", ["table_id"])
    op.create_index("ix_dictionary_tables_table_name", "data_dictionary_tables", ["table_name"])
    op.create_index(
        "ix_dictionary_tables_physical_table", "data_dictionary_tables", ["physical_table"]
    )

    op.create_table(
        "data_dictionary_fields",
        sa.Column("id", sa.String(length=96), primary_key=True),
        sa.Column("table_ref", sa.String(length=96), nullable=False),
        sa.Column("field_name", sa.String(length=255), nullable=False),
        sa.Column("physical_field", sa.String(length=255), nullable=False),
        sa.Column("semantic", sa.Text(), nullable=False, server_default=""),
        sa.Column("aliases_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("data_type", sa.String(length=64), nullable=True),
        sa.Column("unit", sa.String(length=64), nullable=True),
        sa.Column("queryable", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sensitive", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["table_ref"], ["data_dictionary_tables.id"]),
        sa.UniqueConstraint("table_ref", "physical_field", name="uq_dictionary_fields_table_physical"),
    )
    op.create_index("ix_dictionary_fields_table_ref", "data_dictionary_fields", ["table_ref"])
    op.create_index(
        "ix_dictionary_fields_physical_field", "data_dictionary_fields", ["physical_field"]
    )

    op.create_table(
        "data_dictionary_questions",
        sa.Column("id", sa.String(length=96), primary_key=True),
        sa.Column("table_ref", sa.String(length=96), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("query_type", sa.String(length=64), nullable=True),
        sa.Column("example_plan_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["table_ref"], ["data_dictionary_tables.id"]),
    )
    op.create_index(
        "ix_dictionary_questions_table_ref", "data_dictionary_questions", ["table_ref"]
    )

    op.create_table(
        "spatial_region",
        sa.Column("id", sa.String(length=96), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("name_short", sa.String(length=255), nullable=True),
        sa.Column("region_type", sa.String(length=64), nullable=False),
        sa.Column("region_type_name", sa.String(length=128), nullable=True),
        sa.Column("source_table", sa.String(length=255), nullable=True),
        sa.Column("source_id", sa.String(length=96), nullable=True),
        sa.Column("region_code", sa.String(length=64), nullable=True),
        sa.Column("geometry", sa.Text(), nullable=True),
        sa.Column("embedding", sa.JSON(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_spatial_region_name", "spatial_region", ["name"])
    op.create_index("ix_spatial_region_name_short", "spatial_region", ["name_short"])
    op.create_index("ix_spatial_region_region_type", "spatial_region", ["region_type"])
    op.create_index("ix_spatial_region_region_code", "spatial_region", ["region_code"])
    op.create_index(
        "ix_spatial_region_name_type", "spatial_region", ["name", "region_type"]
    )
    op.create_index(
        "ix_spatial_region_short_name_type", "spatial_region", ["name_short", "region_type"]
    )


def downgrade() -> None:
    op.drop_index("ix_spatial_region_short_name_type", table_name="spatial_region")
    op.drop_index("ix_spatial_region_name_type", table_name="spatial_region")
    op.drop_index("ix_spatial_region_region_code", table_name="spatial_region")
    op.drop_index("ix_spatial_region_region_type", table_name="spatial_region")
    op.drop_index("ix_spatial_region_name_short", table_name="spatial_region")
    op.drop_index("ix_spatial_region_name", table_name="spatial_region")
    op.drop_table("spatial_region")
    op.drop_index("ix_dictionary_questions_table_ref", table_name="data_dictionary_questions")
    op.drop_table("data_dictionary_questions")
    op.drop_index("ix_dictionary_fields_physical_field", table_name="data_dictionary_fields")
    op.drop_index("ix_dictionary_fields_table_ref", table_name="data_dictionary_fields")
    op.drop_table("data_dictionary_fields")
    op.drop_index("ix_dictionary_tables_physical_table", table_name="data_dictionary_tables")
    op.drop_index("ix_dictionary_tables_table_name", table_name="data_dictionary_tables")
    op.drop_index("ix_dictionary_tables_table_id", table_name="data_dictionary_tables")
    op.drop_index("ix_dictionary_tables_source_version", table_name="data_dictionary_tables")
    op.drop_table("data_dictionary_tables")
