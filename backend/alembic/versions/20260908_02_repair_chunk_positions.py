"""Repair legacy knowledge chunks whose position was left at the default value."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260908_02"
down_revision: str | None = "20260908_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("knowledge_chunks"):
        return

    metadata = sa.MetaData()
    chunks = sa.Table("knowledge_chunks", metadata, autoload_with=bind)
    rows = bind.execute(
        sa.select(chunks.c.id, chunks.c.document_id).order_by(
            chunks.c.document_id,
            chunks.c.page_start,
            chunks.c.created_at,
            chunks.c.id,
        )
    ).mappings()

    current_document: str | None = None
    position = 0
    for row in rows:
        document_id = str(row["document_id"])
        if document_id != current_document:
            current_document = document_id
            position = 0
        position += 1
        bind.execute(
            chunks.update()
            .where(chunks.c.id == row["id"])
            .values(position=position)
        )

    # Some deployments grant the application role DML access but keep table
    # ownership with the migration role. Position repair is still safe to run
    # in that setup; the optional uniqueness guard can be added by the owner.
    if bind.dialect.name == "postgresql":
        owner = bind.execute(
            sa.text(
                "SELECT tableowner FROM pg_tables "
                "WHERE schemaname = current_schema() AND tablename = :table_name"
            ),
            {"table_name": "knowledge_chunks"},
        ).scalar_one_or_none()
        current_user = bind.execute(sa.text("SELECT current_user")).scalar_one()
        if owner and owner != current_user:
            return

    indexes = {item["name"] for item in inspector.get_indexes("knowledge_chunks")}
    if "uq_knowledge_chunks_document_position" not in indexes:
        op.create_index(
            "uq_knowledge_chunks_document_position",
            "knowledge_chunks",
            ["document_id", "position"],
            unique=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("knowledge_chunks"):
        indexes = {item["name"] for item in inspector.get_indexes("knowledge_chunks")}
        if "uq_knowledge_chunks_document_position" in indexes:
            op.drop_index(
                "uq_knowledge_chunks_document_position",
                table_name="knowledge_chunks",
            )
