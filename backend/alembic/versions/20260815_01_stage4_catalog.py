"""Stage 4 data source catalog and schema registry.

Revision ID: 20260815_01
Revises: 20260814_01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260815_01"
down_revision: str | None = "20260814_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "data_sources",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("source_type", sa.String(64), nullable=False, server_default="postgresql_postgis"),
        sa.Column("connection_ref", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("read_only", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("project_scope_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("connection_ref", name="uq_data_sources_connection_ref"),
    )
    op.create_index("ix_data_sources_status", "data_sources", ["status"])

    op.create_table(
        "schema_registry",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("data_source_id", sa.String(64), sa.ForeignKey("data_sources.id"), nullable=False),
        sa.Column("schema_name", sa.String(128), nullable=False),
        sa.Column("table_name", sa.String(128), nullable=False),
        sa.Column("column_name", sa.String(128), nullable=False),
        sa.Column("data_type", sa.String(128), nullable=False),
        sa.Column("nullable", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("primary_key", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("comment", sa.Text()),
        sa.Column("semantic_aliases_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("unit", sa.String(64)),
        sa.Column("domain_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("project_id", sa.String(64)),
        sa.Column("layer_id", sa.String(64)),
        sa.Column("queryable", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sensitive", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("geometry_column", sa.String(128)),
        sa.Column("geometry_type", sa.String(64)),
        sa.Column("srid", sa.Integer()),
        sa.Column("coordinate_dimension", sa.Integer()),
        sa.Column("spatial_index", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("extent_json", sa.JSON()),
        sa.Column("feature_count_estimate", sa.Integer()),
        sa.Column("schema_version", sa.String(64), nullable=False, server_default="v1"),
        sa.Column("refreshed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "data_source_id",
            "schema_name",
            "table_name",
            "column_name",
            name="uq_schema_registry_source_table_column",
        ),
    )
    op.create_index("ix_schema_registry_data_source_id", "schema_registry", ["data_source_id"])
    op.create_index("ix_schema_registry_project_id", "schema_registry", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_schema_registry_project_id", table_name="schema_registry")
    op.drop_index("ix_schema_registry_data_source_id", table_name="schema_registry")
    op.drop_table("schema_registry")
    op.drop_index("ix_data_sources_status", table_name="data_sources")
    op.drop_table("data_sources")
