"""Harden conversation ownership metadata and event-backed message identity."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260908_01"
down_revision: str | None = "20260907_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns(bind, table: str) -> set[str]:
    return {column["name"] for column in sa.inspect(bind).get_columns(table)}


def _indexes(bind, table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(bind).get_indexes(table)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("conversations"):
        columns = _columns(bind, "conversations")
        if "visibility" not in columns:
            op.add_column(
                "conversations",
                sa.Column(
                    "visibility", sa.String(length=16), nullable=False, server_default="private"
                ),
            )
        if "ownership_status" not in columns:
            op.add_column(
                "conversations",
                sa.Column(
                    "ownership_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default="resolved",
                ),
            )
        if bind.dialect.name == "postgresql" and inspector.has_table("tasks"):
            op.execute(
                sa.text(
                    """
                    UPDATE conversations AS conversation
                    SET user_id = owners.user_id,
                        ownership_status = 'resolved'
                    FROM (
                        SELECT conversation_id, min(user_id) AS user_id
                        FROM tasks
                        WHERE user_id IS NOT NULL
                        GROUP BY conversation_id
                        HAVING count(DISTINCT user_id) = 1
                    ) AS owners
                    WHERE conversation.id = owners.conversation_id
                      AND conversation.user_id IS NULL
                    """
                )
            )
            op.execute(
                sa.text(
                    """
                    UPDATE conversations
                    SET ownership_status = CASE
                        WHEN user_id IS NULL THEN 'legacy_unresolved'
                        ELSE 'resolved'
                    END
                    """
                )
            )
        indexes = _indexes(bind, "conversations")
        if "ix_conversations_owner_visibility_updated" not in indexes:
            op.create_index(
                "ix_conversations_owner_visibility_updated",
                "conversations",
                ["project_id", "user_id", "visibility", "status", "updated_at"],
            )

    if inspector.has_table("messages") and "source_event_id" not in _columns(bind, "messages"):
        op.add_column(
            "messages", sa.Column("source_event_id", sa.String(length=128), nullable=True)
        )
        op.create_index("ix_messages_source_event_id", "messages", ["source_event_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("messages") and "source_event_id" in _columns(bind, "messages"):
        if "ix_messages_source_event_id" in _indexes(bind, "messages"):
            op.drop_index("ix_messages_source_event_id", table_name="messages")
        op.drop_column("messages", "source_event_id")
    if inspector.has_table("conversations"):
        if "ix_conversations_owner_visibility_updated" in _indexes(bind, "conversations"):
            op.drop_index("ix_conversations_owner_visibility_updated", table_name="conversations")
        columns = _columns(bind, "conversations")
        if "ownership_status" in columns:
            op.drop_column("conversations", "ownership_status")
        if "visibility" in columns:
            op.drop_column("conversations", "visibility")
