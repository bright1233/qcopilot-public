"""Add durable project-scoped Agent memory records."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260828_01"
down_revision: str | None = "20260827_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("memory_records"):
        return
    op.create_table(
        "memory_records",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("session_id", sa.String(128), nullable=True),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("memory_type", sa.String(32), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source_refs_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_memory_records_project_id", "memory_records", ["project_id"])
    op.create_index("ix_memory_records_session_id", "memory_records", ["session_id"])
    op.create_index("ix_memory_records_user_id", "memory_records", ["user_id"])
    op.create_index("ix_memory_records_memory_type", "memory_records", ["memory_type"])
    op.create_index("ix_memory_records_category", "memory_records", ["category"])
    op.create_index("ix_memory_records_status", "memory_records", ["status"])
    op.create_index(
        "ix_memory_records_project_session",
        "memory_records",
        ["project_id", "session_id"],
    )
    op.create_index(
        "ix_memory_records_project_status",
        "memory_records",
        ["project_id", "status"],
    )
    op.create_index("ix_memory_records_created_at", "memory_records", ["created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("memory_records"):
        op.drop_table("memory_records")
