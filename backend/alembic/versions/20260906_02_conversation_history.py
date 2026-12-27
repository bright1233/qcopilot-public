"""Complete conversation ownership and history query indexes."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260906_02"
down_revision: str | None = "20260906_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("conversations"):
        return

    existing_indexes = {item["name"] for item in inspector.get_indexes("conversations")}
    if "ix_conversations_user_project_updated" not in existing_indexes:
        op.create_index(
            "ix_conversations_user_project_updated",
            "conversations",
            ["user_id", "project_id", "updated_at"],
        )

    # Older rows were created before actor propagation was enabled. Associate
    # those rows with the first known task owner so they remain visible to the
    # correct account while normal users stay isolated going forward.
    if inspector.has_table("tasks") and bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                """
                UPDATE conversations AS conversation
                SET user_id = task.user_id
                FROM (
                    SELECT DISTINCT ON (conversation_id) conversation_id, user_id
                    FROM tasks
                    WHERE user_id IS NOT NULL
                    ORDER BY conversation_id, created_at ASC
                ) AS task
                WHERE conversation.id = task.conversation_id
                  AND conversation.user_id IS NULL
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "ix_conversations_user_project_updated" in {
        item["name"] for item in inspector.get_indexes("conversations")
    }:
        op.drop_index("ix_conversations_user_project_updated", table_name="conversations")
