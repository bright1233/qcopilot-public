"""Add persisted Agent Gateway trace rows."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260828_02"
down_revision: str | None = "20260828_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("agent_traces"):
        return
    op.create_table(
        "agent_traces",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("trace_id", sa.String(96), nullable=False),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("session_id", sa.String(128), nullable=True),
        sa.Column("mission_id", sa.String(96), nullable=True),
        sa.Column("task_id", sa.String(64), nullable=False),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("parent_trace_id", sa.String(96), nullable=True),
        sa.Column("agent_name", sa.String(96), nullable=False),
        sa.Column("event_type", sa.String(96), nullable=False),
        sa.Column("model_provider", sa.String(64), nullable=True),
        sa.Column("model_name", sa.String(128), nullable=True),
        sa.Column("input_token_count", sa.Integer(), nullable=True),
        sa.Column("output_token_count", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("tool_calls_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="running"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("cost_estimate", sa.Float(), nullable=True),
        sa.Column("payload_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    indexes = {
        "ix_agent_traces_trace_id": ["trace_id"],
        "ix_agent_traces_request_id": ["request_id"],
        "ix_agent_traces_session_id": ["session_id"],
        "ix_agent_traces_mission_id": ["mission_id"],
        "ix_agent_traces_task_id": ["task_id"],
        "ix_agent_traces_project_id": ["project_id"],
        "ix_agent_traces_parent_trace_id": ["parent_trace_id"],
        "ix_agent_traces_event_type": ["event_type"],
        "ix_agent_traces_status": ["status"],
        "ix_agent_traces_created_at": ["created_at"],
        "ix_agent_traces_task_created": ["task_id", "created_at"],
        "ix_agent_traces_project_created": ["project_id", "created_at"],
    }
    for name, columns in indexes.items():
        op.create_index(name, "agent_traces", columns)


def downgrade() -> None:
    bind = op.get_bind()
    if sa.inspect(bind).has_table("agent_traces"):
        op.drop_table("agent_traces")
