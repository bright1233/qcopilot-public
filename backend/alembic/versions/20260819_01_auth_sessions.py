"""Add durable authentication credentials and refresh sessions."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260819_01"
down_revision: str | None = "20260818_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_column(table_name: str, column_name: str) -> bool:
    return column_name in {
        item["name"] for item in sa.inspect(op.get_bind()).get_columns(table_name)
    }


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("users"):
        if not _has_column("users", "password_hash"):
            op.add_column("users", sa.Column("password_hash", sa.String(255), nullable=True))
        if not _has_column("users", "created_at"):
            op.add_column("users", sa.Column("created_at", sa.DateTime(timezone=True)))

    if not inspector.has_table("auth_sessions"):
        op.create_table(
            "auth_sessions",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("user_id", sa.String(64), nullable=False),
            sa.Column("refresh_token_hash", sa.String(128), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("refresh_token_hash", name="uq_auth_sessions_refresh_hash"),
        )
    existing_indexes = {item["name"] for item in sa.inspect(bind).get_indexes("auth_sessions")}
    if "ix_auth_sessions_user_id" not in existing_indexes:
        op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    if "ix_auth_sessions_refresh_token_hash" not in existing_indexes:
        op.create_index(
            "ix_auth_sessions_refresh_token_hash",
            "auth_sessions",
            ["refresh_token_hash"],
            unique=True,
        )
    if "ix_auth_sessions_expires_at" not in existing_indexes:
        op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("auth_sessions"):
        for index_name in (
            "ix_auth_sessions_expires_at",
            "ix_auth_sessions_refresh_token_hash",
            "ix_auth_sessions_user_id",
        ):
            if index_name in {item["name"] for item in sa.inspect(bind).get_indexes("auth_sessions")}: 
                op.drop_index(index_name, table_name="auth_sessions")
        op.drop_table("auth_sessions")
    if inspector.has_table("users"):
        if _has_column("users", "created_at"):
            op.drop_column("users", "created_at")
        if _has_column("users", "password_hash"):
            op.drop_column("users", "password_hash")
