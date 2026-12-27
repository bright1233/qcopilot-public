"""Stage 6 GIS workflow definitions, runs, artifacts and events."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260816_04"
down_revision: str | None = "20260816_03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json(default: str) -> sa.TextClause:
    return sa.text(f"'{default}'")


def _create_workflows() -> None:
    op.create_table(
        "workflows",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("project_id", sa.String(64), nullable=False, server_default="project_001"),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("scope_type", sa.String(32), nullable=False, server_default="project"),
        sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
        sa.Column("source_type", sa.String(32), nullable=False, server_default="manual"),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("definition", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_workflows_project_id", "workflows", ["project_id"])
    op.create_index("ix_workflows_status", "workflows", ["status"])


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("workflows"):
        _create_workflows()
    else:
        existing = {column["name"] for column in inspector.get_columns("workflows")}
        additions = {
            "project_id": sa.Column("project_id", sa.String(64), nullable=False, server_default="project_001"),
            "description": sa.Column("description", sa.Text(), nullable=False, server_default=""),
            "scope_type": sa.Column("scope_type", sa.String(32), nullable=False, server_default="project"),
            "created_by": sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            "source_type": sa.Column("source_type", sa.String(32), nullable=False, server_default="manual"),
            "current_version": sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
            "status": sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
            "created_at": sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            "updated_at": sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        }
        for name, column in additions.items():
            if name not in existing:
                op.add_column("workflows", column)
        if "project_id" not in existing:
            op.create_index("ix_workflows_project_id", "workflows", ["project_id"])
        if "status" not in existing:
            op.create_index("ix_workflows_status", "workflows", ["status"])

    op.create_table(
        "workflow_versions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("workflow_id", sa.String(64), sa.ForeignKey("workflows.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("definition_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("validated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("validation_result_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("published", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("workflow_id", "version", name="uq_workflow_versions_workflow_version"),
    )
    op.create_index("ix_workflow_versions_workflow_id", "workflow_versions", ["workflow_id"])
    op.create_index("ix_workflow_versions_published", "workflow_versions", ["published"])

    op.create_table(
        "workflow_runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("workflow_id", sa.String(64), nullable=False),
        sa.Column("workflow_version", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("task_id", sa.String(64)),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("progress", sa.Float(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
        sa.Column("input_bindings_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("output_artifacts_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("error_code", sa.String(128)),
        sa.Column("error_message", sa.Text()),
        sa.Column("execution_context_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("pause_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_workflow_runs_workflow_id", "workflow_runs", ["workflow_id"])
    op.create_index("ix_workflow_runs_project_id", "workflow_runs", ["project_id"])
    op.create_index("ix_workflow_runs_task_id", "workflow_runs", ["task_id"])
    op.create_index("ix_workflow_runs_status", "workflow_runs", ["status"])

    op.create_table(
        "workflow_node_runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("workflow_run_id", sa.String(64), sa.ForeignKey("workflow_runs.id"), nullable=False),
        sa.Column("node_id", sa.String(64), nullable=False),
        sa.Column("tool_name", sa.String(128), nullable=False),
        sa.Column("tool_version", sa.String(32), nullable=False, server_default="v1"),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("progress", sa.Float(), nullable=False, server_default="0"),
        sa.Column("input_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("params_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("output_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("artifact_ids", sa.JSON(), nullable=False, server_default=_json("[]")),
        sa.Column("worker_task_id", sa.String(128)),
        sa.Column("worker_name", sa.String(128)),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("error_code", sa.String(128)),
        sa.Column("error_message", sa.Text()),
        sa.UniqueConstraint("workflow_run_id", "node_id", name="uq_workflow_node_runs_run_node"),
    )
    op.create_index("ix_workflow_node_runs_workflow_run_id", "workflow_node_runs", ["workflow_run_id"])
    op.create_index("ix_workflow_node_runs_status", "workflow_node_runs", ["status"])

    op.create_table(
        "workflow_artifacts",
        sa.Column("id", sa.String(96), primary_key=True),
        sa.Column("project_id", sa.String(64), nullable=False),
        sa.Column("workflow_run_id", sa.String(64), sa.ForeignKey("workflow_runs.id"), nullable=False),
        sa.Column("node_run_id", sa.String(64), sa.ForeignKey("workflow_node_runs.id"), nullable=False),
        sa.Column("artifact_type", sa.String(32), nullable=False),
        sa.Column("format", sa.String(32), nullable=False),
        sa.Column("storage_uri", sa.String(1024), nullable=False),
        sa.Column("layer_id", sa.String(64)),
        sa.Column("crs", sa.String(128)),
        sa.Column("geometry_type", sa.String(64)),
        sa.Column("bbox_json", sa.JSON()),
        sa.Column("size_bytes", sa.Integer()),
        sa.Column("checksum", sa.String(128)),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("temporary", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_workflow_artifacts_project_id", "workflow_artifacts", ["project_id"])
    op.create_index("ix_workflow_artifacts_workflow_run_id", "workflow_artifacts", ["workflow_run_id"])
    op.create_index("ix_workflow_artifacts_node_run_id", "workflow_artifacts", ["node_run_id"])
    op.create_index("ix_workflow_artifacts_layer_id", "workflow_artifacts", ["layer_id"])
    op.create_index("ix_workflow_artifacts_temporary", "workflow_artifacts", ["temporary"])

    op.create_table(
        "workflow_events",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("workflow_run_id", sa.String(64), sa.ForeignKey("workflow_runs.id"), nullable=False),
        sa.Column("task_id", sa.String(64)),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(96), nullable=False),
        sa.Column("data_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.UniqueConstraint("workflow_run_id", "sequence", name="uq_workflow_events_run_sequence"),
    )
    op.create_index("ix_workflow_events_workflow_run_id", "workflow_events", ["workflow_run_id"])
    op.create_index("ix_workflow_events_task_id", "workflow_events", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_workflow_events_task_id", table_name="workflow_events")
    op.drop_index("ix_workflow_events_workflow_run_id", table_name="workflow_events")
    op.drop_table("workflow_events")
    op.drop_index("ix_workflow_artifacts_temporary", table_name="workflow_artifacts")
    op.drop_index("ix_workflow_artifacts_layer_id", table_name="workflow_artifacts")
    op.drop_index("ix_workflow_artifacts_node_run_id", table_name="workflow_artifacts")
    op.drop_index("ix_workflow_artifacts_workflow_run_id", table_name="workflow_artifacts")
    op.drop_index("ix_workflow_artifacts_project_id", table_name="workflow_artifacts")
    op.drop_table("workflow_artifacts")
    op.drop_index("ix_workflow_node_runs_status", table_name="workflow_node_runs")
    op.drop_index("ix_workflow_node_runs_workflow_run_id", table_name="workflow_node_runs")
    op.drop_table("workflow_node_runs")
    op.drop_index("ix_workflow_runs_status", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_task_id", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_project_id", table_name="workflow_runs")
    op.drop_index("ix_workflow_runs_workflow_id", table_name="workflow_runs")
    op.drop_table("workflow_runs")
    op.drop_index("ix_workflow_versions_published", table_name="workflow_versions")
    op.drop_index("ix_workflow_versions_workflow_id", table_name="workflow_versions")
    op.drop_table("workflow_versions")
    op.drop_index("ix_workflows_status", table_name="workflows")
    op.drop_index("ix_workflows_project_id", table_name="workflows")
    op.drop_table("workflows")
