"""Correlate workflow planning LLM calls with their durable audit record."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260925_02"
down_revision: str | None = "20260925_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("llm_call_logs"):
        return
    columns = {item["name"] for item in inspector.get_columns("llm_call_logs")}
    if "planning_request_id" not in columns:
        op.add_column(
            "llm_call_logs",
            sa.Column("planning_request_id", sa.String(length=96), nullable=True),
        )
    indexes = {item["name"] for item in inspector.get_indexes("llm_call_logs")}
    if "ix_llm_call_logs_planning_request_id" not in indexes:
        op.create_index(
            "ix_llm_call_logs_planning_request_id",
            "llm_call_logs",
            ["planning_request_id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("llm_call_logs"):
        return
    indexes = {item["name"] for item in inspector.get_indexes("llm_call_logs")}
    if "ix_llm_call_logs_planning_request_id" in indexes:
        op.drop_index("ix_llm_call_logs_planning_request_id", table_name="llm_call_logs")
    columns = {item["name"] for item in inspector.get_columns("llm_call_logs")}
    if "planning_request_id" in columns:
        op.drop_column("llm_call_logs", "planning_request_id")
