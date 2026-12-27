"""Add expiry metadata to reviewed MCP bindings."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260819_02"
down_revision: str | None = "20260819_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("mcp_tool_bindings")}
    if "expires_at" not in columns:
        op.add_column(
            "mcp_tool_bindings",
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("mcp_tool_bindings")}
    if "expires_at" in columns:
        op.drop_column("mcp_tool_bindings", "expires_at")
