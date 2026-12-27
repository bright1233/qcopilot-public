"""Add spatial region aliases and hierarchy relations.

Revision ID: 20260918_05
Revises: 20260918_04
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20260918_05"
down_revision: str | None = "20260918_04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "spatial_region_aliases",
        sa.Column("id", sa.String(length=96), primary_key=True),
        sa.Column("region_id", sa.String(length=96), nullable=False),
        sa.Column("alias", sa.String(length=255), nullable=False),
        sa.Column("alias_type", sa.String(length=64), nullable=False, server_default="manual"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("source", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="published"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["region_id"], ["spatial_region.id"]),
        sa.UniqueConstraint("region_id", "alias", name="uq_spatial_region_alias_region_alias"),
    )
    op.create_index("ix_spatial_region_aliases_region_id", "spatial_region_aliases", ["region_id"])
    op.create_index("ix_spatial_region_aliases_alias", "spatial_region_aliases", ["alias"])
    op.create_index("ix_spatial_region_aliases_status", "spatial_region_aliases", ["status"])
    op.create_table(
        "spatial_region_relations",
        sa.Column("id", sa.String(length=96), primary_key=True),
        sa.Column("parent_region_id", sa.String(length=96), nullable=False),
        sa.Column("child_region_id", sa.String(length=96), nullable=False),
        sa.Column("relation_type", sa.String(length=64), nullable=False, server_default="contains"),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["parent_region_id"], ["spatial_region.id"]),
        sa.ForeignKeyConstraint(["child_region_id"], ["spatial_region.id"]),
        sa.UniqueConstraint(
            "parent_region_id",
            "child_region_id",
            "relation_type",
            name="uq_spatial_region_relation_parent_child_type",
        ),
    )
    op.create_index("ix_spatial_region_relations_parent_region_id", "spatial_region_relations", ["parent_region_id"])
    op.create_index("ix_spatial_region_relations_child_region_id", "spatial_region_relations", ["child_region_id"])


def downgrade() -> None:
    op.drop_index("ix_spatial_region_relations_child_region_id", table_name="spatial_region_relations")
    op.drop_index("ix_spatial_region_relations_parent_region_id", table_name="spatial_region_relations")
    op.drop_table("spatial_region_relations")
    op.drop_index("ix_spatial_region_aliases_status", table_name="spatial_region_aliases")
    op.drop_index("ix_spatial_region_aliases_alias", table_name="spatial_region_aliases")
    op.drop_index("ix_spatial_region_aliases_region_id", table_name="spatial_region_aliases")
    op.drop_table("spatial_region_aliases")
