"""Repair knowledge-base columns required by the runtime ORM.

The original knowledge parity migration is intentionally kept unchanged.  This
follow-up is idempotent so an already partially migrated installation can be
upgraded safely without dropping user data or re-running the full migration.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260907_02"
down_revision: str | None = "20260907_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("knowledge_bases"):
        return

    columns = {item["name"] for item in inspector.get_columns("knowledge_bases")}
    if "maintainer_id" not in columns:
        op.add_column(
            "knowledge_bases",
            sa.Column("maintainer_id", sa.String(length=64), nullable=True),
        )

    indexes = {item["name"] for item in inspector.get_indexes("knowledge_bases")}
    if "ix_knowledge_bases_maintainer_id" not in indexes:
        op.create_index(
            "ix_knowledge_bases_maintainer_id",
            "knowledge_bases",
            ["maintainer_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("knowledge_bases"):
        return

    indexes = {item["name"] for item in inspector.get_indexes("knowledge_bases")}
    if "ix_knowledge_bases_maintainer_id" in indexes:
        op.drop_index("ix_knowledge_bases_maintainer_id", table_name="knowledge_bases")

    columns = {item["name"] for item in inspector.get_columns("knowledge_bases")}
    if "maintainer_id" in columns:
        op.drop_column("knowledge_bases", "maintainer_id")
