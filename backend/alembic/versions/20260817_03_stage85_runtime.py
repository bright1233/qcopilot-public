"""Stage 8.5 durable retry, cancellation and recovery fields."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260817_03"
down_revision: str | None = "20260817_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ensure_columns(bind, table: str, columns: dict[str, sa.Column]) -> None:
    existing = {item["name"] for item in sa.inspect(bind).get_columns(table)}
    for name, column in columns.items():
        if name not in existing:
            op.add_column(table, column)


def upgrade() -> None:
    bind = op.get_bind()
    _ensure_columns(
        bind,
        "mcp_executions",
        {
            "retry_count": sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
            "cancel_requested": sa.Column(
                "cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
        },
    )
    if not sa.inspect(bind).has_table("mcp_execution_attempts"):
        op.create_table(
            "mcp_execution_attempts",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("execution_id", sa.String(96), nullable=False),
            sa.Column("attempt", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="running"),
            sa.Column("request_sent", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("error_code", sa.String(128), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("artifact_ids_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("mcp_execution_attempts")}
    if "uq_mcp_execution_attempt" not in indexes:
        op.create_index(
            "uq_mcp_execution_attempt",
            "mcp_execution_attempts",
            ["execution_id", "attempt"],
            unique=True,
        )
    if "ix_mcp_execution_attempts_execution_id" not in indexes:
        op.create_index(
            "ix_mcp_execution_attempts_execution_id",
            "mcp_execution_attempts",
            ["execution_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("mcp_execution_attempts"):
        op.drop_table("mcp_execution_attempts")
    existing = {item["name"] for item in sa.inspect(bind).get_columns("mcp_executions")}
    if "cancel_requested" in existing:
        op.drop_column("mcp_executions", "cancel_requested")
    if "retry_count" in existing:
        op.drop_column("mcp_executions", "retry_count")
