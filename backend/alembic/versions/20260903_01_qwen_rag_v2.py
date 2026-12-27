"""Add the native 1024-dimensional Qwen retrieval vector space."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260903_01"
down_revision: str | None = "20260828_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_index(bind: sa.Connection, name: str) -> bool:
    return any(item["name"] == name for item in sa.inspect(bind).get_indexes("knowledge_chunks"))


def _has_column(bind: sa.Connection, name: str) -> bool:
    rows = bind.execute(
        sa.text(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = 'knowledge_chunks' "
            "AND column_name = :name"
        ),
        {"name": name},
    ).all()
    return bool(rows)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("knowledge_chunks"):
        return

    if not _has_column(bind, "embedding_v2"):
        op.add_column(
            "knowledge_chunks",
            sa.Column("embedding_v2", sa.Text(), nullable=True),
        )
        bind.execute(
            sa.text(
                "ALTER TABLE knowledge_chunks ALTER COLUMN embedding_v2 "
                "TYPE vector(1024) USING embedding_v2::vector"
            )
        )

    if not _has_index(bind, "ix_knowledge_chunks_embedding_v2_hnsw"):
        op.create_index(
            "ix_knowledge_chunks_embedding_v2_hnsw",
            "knowledge_chunks",
            ["embedding_v2"],
            postgresql_using="hnsw",
            postgresql_ops={"embedding_v2": "vector_cosine_ops"},
            postgresql_where=sa.text("embedding_v2 IS NOT NULL"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("knowledge_chunks"):
        return
    if _has_index(bind, "ix_knowledge_chunks_embedding_v2_hnsw"):
        op.drop_index("ix_knowledge_chunks_embedding_v2_hnsw", table_name="knowledge_chunks")
    if _has_column(bind, "embedding_v2"):
        op.drop_column("knowledge_chunks", "embedding_v2")
