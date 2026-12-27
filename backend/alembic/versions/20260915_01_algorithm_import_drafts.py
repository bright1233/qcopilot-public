"""Add non-executable provider algorithm import drafts."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260915_01"
down_revision: str | None = "20260914_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("algorithm_import_drafts"):
        return
    op.create_table(
        "algorithm_import_drafts",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("source_algorithm_id", sa.String(length=255), nullable=False),
        sa.Column("provider_version", sa.String(length=64), nullable=True),
        sa.Column("suggested_name", sa.String(length=128), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("contract_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("raw_metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_algorithm_import_drafts_provider", "algorithm_import_drafts", ["provider"])
    op.create_index(
        "ix_algorithm_import_drafts_source_algorithm_id",
        "algorithm_import_drafts",
        ["source_algorithm_id"],
    )
    op.create_index("ix_algorithm_import_drafts_status", "algorithm_import_drafts", ["status"])
    op.create_index("ix_algorithm_import_drafts_owner_id", "algorithm_import_drafts", ["owner_id"])


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("algorithm_import_drafts"):
        return
    op.drop_index("ix_algorithm_import_drafts_owner_id", table_name="algorithm_import_drafts")
    op.drop_index("ix_algorithm_import_drafts_status", table_name="algorithm_import_drafts")
    op.drop_index(
        "ix_algorithm_import_drafts_source_algorithm_id",
        table_name="algorithm_import_drafts",
    )
    op.drop_index("ix_algorithm_import_drafts_provider", table_name="algorithm_import_drafts")
    op.drop_table("algorithm_import_drafts")
