"""Stage 5 pgvector column and index metadata."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260816_02"
down_revision: str | None = "20260816_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("ALTER TABLE knowledge_chunks ADD COLUMN embedding vector(128)")
    op.create_index("ix_knowledge_chunks_embedding_version", "knowledge_chunks", ["embedding_version"])
    op.execute(
        "CREATE INDEX ix_knowledge_chunks_embedding_hnsw "
        "ON knowledge_chunks USING hnsw (embedding vector_cosine_ops) "
        "WHERE embedding IS NOT NULL"
    )
    op.create_table(
        "knowledge_index_metadata",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), nullable=False),
        sa.Column("knowledge_version_id", sa.String(64), sa.ForeignKey("knowledge_versions.id"), nullable=False),
        sa.Column("index_kind", sa.String(32), nullable=False),
        sa.Column("index_name", sa.String(128), nullable=False),
        sa.Column("dimension", sa.Integer(), nullable=False),
        sa.Column("metric", sa.String(32), nullable=False, server_default="cosine"),
        sa.Column("index_type", sa.String(32), nullable=False, server_default="hnsw"),
        sa.Column("status", sa.String(32), nullable=False, server_default="ready"),
        sa.Column("parameters_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_knowledge_index_metadata_knowledge_base_id", "knowledge_index_metadata", ["knowledge_base_id"])
    op.create_index("ix_knowledge_index_metadata_knowledge_version_id", "knowledge_index_metadata", ["knowledge_version_id"])
    op.create_index("ix_knowledge_index_metadata_status", "knowledge_index_metadata", ["status"])


def downgrade() -> None:
    op.drop_index("ix_knowledge_index_metadata_status", table_name="knowledge_index_metadata")
    op.drop_index("ix_knowledge_index_metadata_knowledge_version_id", table_name="knowledge_index_metadata")
    op.drop_index("ix_knowledge_index_metadata_knowledge_base_id", table_name="knowledge_index_metadata")
    op.drop_table("knowledge_index_metadata")
    op.execute("DROP INDEX IF EXISTS ix_knowledge_chunks_embedding_hnsw")
    op.drop_index("ix_knowledge_chunks_embedding_version", table_name="knowledge_chunks")
    op.execute("ALTER TABLE knowledge_chunks DROP COLUMN embedding")
