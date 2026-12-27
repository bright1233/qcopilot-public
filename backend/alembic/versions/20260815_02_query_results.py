"""Persist Stage 4 query result references and bounded feature pages."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260815_02"
down_revision: str | None = "20260815_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "query_results",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("task_id", sa.String(64), nullable=False),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("data_source_id", sa.String(64), nullable=False),
        sa.Column("query_type", sa.String(32), nullable=False),
        sa.Column("query_plan_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("schema_version", sa.String(64), nullable=False),
        sa.Column("safe_sql_hash", sa.String(64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("geometry_type", sa.String(64)),
        sa.Column("srid", sa.Integer()),
        sa.Column("bbox_json", sa.JSON()),
        sa.Column("status", sa.String(32), nullable=False, server_default="completed"),
        sa.Column("rows_json", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_query_results_task_id", "query_results", ["task_id"])
    op.create_index("ix_query_results_project_id", "query_results", ["project_id"])
    op.create_index("ix_query_results_status", "query_results", ["status"])


def downgrade() -> None:
    op.drop_index("ix_query_results_status", table_name="query_results")
    op.drop_index("ix_query_results_project_id", table_name="query_results")
    op.drop_index("ix_query_results_task_id", table_name="query_results")
    op.drop_table("query_results")
