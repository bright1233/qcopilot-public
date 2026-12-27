"""Stage 5 PostgreSQL full-text search index."""

from collections.abc import Sequence

from alembic import op

import sqlalchemy as sa

revision: str = "20260816_03"
down_revision: str | None = "20260816_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE knowledge_chunks ADD COLUMN fts_document tsvector")
    op.execute(
        "CREATE INDEX ix_knowledge_chunks_fts_gin "
        "ON knowledge_chunks USING gin (fts_document)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_knowledge_chunks_fts_gin")
    op.execute("ALTER TABLE knowledge_chunks DROP COLUMN fts_document")
