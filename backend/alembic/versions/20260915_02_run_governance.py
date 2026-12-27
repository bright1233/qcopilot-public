"""Add leases, heartbeats and recovery audit fields to durable runs."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260915_02"
down_revision: str | None = "20260915_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _add_columns(table: str, columns: list[sa.Column]) -> None:
    existing = {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}
    for column in columns:
        if column.name not in existing:
            op.add_column(table, column)


def upgrade() -> None:
    _add_columns(
        "workflow_runs",
        [
            sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_transition_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="3600"),
            sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
            sa.Column("recovery_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("recovery_reason", sa.String(length=255), nullable=True),
            sa.Column("terminal_reason", sa.String(length=255), nullable=True),
            sa.Column("worker_task_id", sa.String(length=128), nullable=True),
            sa.Column("worker_name", sa.String(length=128), nullable=True),
        ],
    )
    _add_columns(
        "workflow_node_runs",
        [
            sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_transition_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="1800"),
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
            sa.Column("recovery_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("recovery_reason", sa.String(length=255), nullable=True),
            sa.Column("terminal_reason", sa.String(length=255), nullable=True),
        ],
    )
    _add_columns(
        "tasks",
        [
            sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_transition_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="1800"),
            sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
            sa.Column("recovery_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("recovery_reason", sa.String(length=255), nullable=True),
            sa.Column("terminal_reason", sa.String(length=255), nullable=True),
            sa.Column("worker_task_id", sa.String(length=128), nullable=True),
            sa.Column("worker_name", sa.String(length=128), nullable=True),
        ],
    )
    _add_columns(
        "confirmations",
        [sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True)],
    )
    op.create_index(
        "ix_workflow_runs_lease_expires_at",
        "workflow_runs",
        ["lease_expires_at"],
        if_not_exists=True,
    )
    op.create_index(
        "ix_workflow_node_runs_lease_expires_at",
        "workflow_node_runs",
        ["lease_expires_at"],
        if_not_exists=True,
    )
    op.create_index("ix_tasks_lease_expires_at", "tasks", ["lease_expires_at"], if_not_exists=True)
    op.create_index(
        "ix_confirmations_expires_at", "confirmations", ["expires_at"], if_not_exists=True
    )


def downgrade() -> None:
    for table, columns in (
        ("confirmations", ["expires_at"]),
        (
            "tasks",
            [
                "worker_name", "worker_task_id", "terminal_reason", "recovery_reason",
                "recovery_count", "max_attempts", "attempt", "timeout_seconds",
                "last_transition_at", "lease_expires_at", "heartbeat_at",
            ],
        ),
        (
            "workflow_node_runs",
            [
                "terminal_reason", "recovery_reason", "recovery_count", "max_attempts",
                "timeout_seconds", "last_transition_at", "lease_expires_at", "heartbeat_at",
            ],
        ),
        (
            "workflow_runs",
            [
                "worker_name", "worker_task_id", "terminal_reason", "recovery_reason",
                "recovery_count", "max_attempts", "attempt", "timeout_seconds",
                "last_transition_at", "lease_expires_at", "heartbeat_at",
            ],
        ),
    ):
        for column in columns:
            op.drop_column(table, column)
