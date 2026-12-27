"""Stage 9 persistent Mission orchestration domain."""

# The migration keeps DDL declarations readable and mirrors existing migrations.
# ruff: noqa: E501

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260817_04"
down_revision: str | None = "20260817_03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json(default: str) -> sa.TextClause:
    return sa.text(f"'{default}'")


def _index(bind, name: str, table: str, columns: list[str], *, unique: bool = False) -> None:
    if name not in {item["name"] for item in sa.inspect(bind).get_indexes(table)}:
        op.create_index(name, table, columns, unique=unique)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("missions"):
        op.create_table(
            "missions",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("project_id", sa.String(64), sa.ForeignKey("projects.id"), nullable=False),
            sa.Column("organization_id", sa.String(64), nullable=True),
            sa.Column("owner_user_id", sa.String(64), nullable=True),
            sa.Column("title", sa.String(255), nullable=False, server_default=""),
            sa.Column("goal", sa.Text(), nullable=False, server_default=""),
            sa.Column("mission_type", sa.String(64), nullable=False, server_default="mission"),
            sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
            sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    _index(bind, "ix_missions_project_id", "missions", ["project_id"])
    _index(bind, "ix_missions_organization_id", "missions", ["organization_id"])
    _index(bind, "ix_missions_owner_user_id", "missions", ["owner_user_id"])
    _index(bind, "ix_missions_status", "missions", ["status"])
    _index(bind, "ix_missions_project_status", "missions", ["project_id", "status"])

    if not inspector.has_table("mission_runs"):
        op.create_table(
            "mission_runs",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_id", sa.String(96), sa.ForeignKey("missions.id"), nullable=False),
            sa.Column("conversation_id", sa.String(96), nullable=True),
            sa.Column("task_id", sa.String(64), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="planning"),
            sa.Column("plan_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("current_step_id", sa.String(96), nullable=True),
            sa.Column("budget_policy_id", sa.String(96), nullable=True),
            sa.Column("permission_snapshot_id", sa.String(96), nullable=True),
            sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("error_code", sa.String(128), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    _index(bind, "ix_mission_runs_mission_id", "mission_runs", ["mission_id"])
    _index(bind, "ix_mission_runs_conversation_id", "mission_runs", ["conversation_id"])
    _index(bind, "ix_mission_runs_task_id", "mission_runs", ["task_id"])
    _index(bind, "ix_mission_runs_status", "mission_runs", ["status"])
    _index(bind, "ix_mission_runs_current_step_id", "mission_runs", ["current_step_id"])
    _index(bind, "ix_mission_runs_mission_status", "mission_runs", ["mission_id", "status"])

    if not inspector.has_table("mission_steps"):
        op.create_table(
            "mission_steps",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_id", sa.String(96), sa.ForeignKey("missions.id"), nullable=False),
            sa.Column("step_key", sa.String(96), nullable=False),
            sa.Column("step_type", sa.String(32), nullable=False),
            sa.Column("agent_id", sa.String(64), nullable=False),
            sa.Column("goal", sa.Text(), nullable=False, server_default=""),
            sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("dependencies_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("allowed_tools_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("input_refs_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("output_contract_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("evidence_policy_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("budget_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("confirmation_policy_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("condition_json", sa.JSON(), nullable=True),
            sa.Column("optional", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.UniqueConstraint("mission_id", "step_key", name="uq_mission_steps_mission_step_key"),
        )
    _index(bind, "ix_mission_steps_mission_id", "mission_steps", ["mission_id"])
    _index(bind, "ix_mission_steps_mission_order", "mission_steps", ["mission_id", "order_index"])

    if not inspector.has_table("mission_step_runs"):
        op.create_table(
            "mission_step_runs",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_run_id", sa.String(96), sa.ForeignKey("mission_runs.id"), nullable=False),
            sa.Column("step_id", sa.String(96), sa.ForeignKey("mission_steps.id"), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("plan_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("delegation_id", sa.String(96), nullable=True),
            sa.Column("input_refs_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("output_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("error_code", sa.String(128), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.UniqueConstraint("mission_run_id", "step_id", "attempt", name="uq_mission_step_runs_attempt"),
        )
    _index(bind, "ix_mission_step_runs_mission_run_id", "mission_step_runs", ["mission_run_id"])
    _index(bind, "ix_mission_step_runs_step_id", "mission_step_runs", ["step_id"])
    _index(bind, "ix_mission_step_runs_status", "mission_step_runs", ["status"])
    _index(bind, "ix_mission_step_runs_delegation_id", "mission_step_runs", ["delegation_id"])

    if not inspector.has_table("mission_delegations"):
        op.create_table(
            "mission_delegations",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_run_id", sa.String(96), sa.ForeignKey("mission_runs.id"), nullable=False),
            sa.Column("step_run_id", sa.String(96), sa.ForeignKey("mission_step_runs.id"), nullable=False),
            sa.Column("step_id", sa.String(96), sa.ForeignKey("mission_steps.id"), nullable=False),
            sa.Column("agent_id", sa.String(64), nullable=False),
            sa.Column("goal", sa.Text(), nullable=False, server_default=""),
            sa.Column("input_refs_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("allowed_tool_ids_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("expected_output_schema_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("evidence_requirements_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("artifact_requirements_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("permission_snapshot_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("budget_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="300"),
            sa.Column("retry_policy_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("result_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("error_code", sa.String(128), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.UniqueConstraint("step_run_id", "attempt", name="uq_mission_delegations_step_attempt"),
        )
    _index(bind, "ix_mission_delegations_mission_run_id", "mission_delegations", ["mission_run_id"])
    _index(bind, "ix_mission_delegations_step_run_id", "mission_delegations", ["step_run_id"])
    _index(bind, "ix_mission_delegations_step_id", "mission_delegations", ["step_id"])
    _index(bind, "ix_mission_delegations_agent_id", "mission_delegations", ["agent_id"])
    _index(bind, "ix_mission_delegations_status", "mission_delegations", ["status"])

    if not inspector.has_table("mission_context_items"):
        op.create_table(
            "mission_context_items",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_run_id", sa.String(96), sa.ForeignKey("mission_runs.id"), nullable=False),
            sa.Column("project_id", sa.String(64), sa.ForeignKey("projects.id"), nullable=False),
            sa.Column("item_type", sa.String(48), nullable=False),
            sa.Column("item_key", sa.String(128), nullable=False),
            sa.Column("summary", sa.Text(), nullable=False, server_default=""),
            sa.Column("value_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("source_ref_json", sa.JSON(), nullable=True),
            sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.UniqueConstraint("mission_run_id", "item_key", name="uq_mission_context_run_item_key"),
        )
    _index(bind, "ix_mission_context_items_mission_run_id", "mission_context_items", ["mission_run_id"])
    _index(bind, "ix_mission_context_items_project_id", "mission_context_items", ["project_id"])
    _index(bind, "ix_mission_context_items_item_type", "mission_context_items", ["item_type"])

    if not inspector.has_table("mission_evidence"):
        op.create_table(
            "mission_evidence",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_run_id", sa.String(96), sa.ForeignKey("mission_runs.id"), nullable=False),
            sa.Column("project_id", sa.String(64), sa.ForeignKey("projects.id"), nullable=False),
            sa.Column("source_type", sa.String(64), nullable=False),
            sa.Column("source_ref", sa.String(255), nullable=False),
            sa.Column("summary", sa.Text(), nullable=False, server_default=""),
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("validity", sa.String(32), nullable=False, server_default="valid"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.UniqueConstraint("mission_run_id", "source_type", "source_ref", name="uq_mission_evidence_ref"),
        )
    _index(bind, "ix_mission_evidence_mission_run_id", "mission_evidence", ["mission_run_id"])
    _index(bind, "ix_mission_evidence_project_id", "mission_evidence", ["project_id"])

    if not inspector.has_table("mission_decisions"):
        op.create_table(
            "mission_decisions",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_run_id", sa.String(96), sa.ForeignKey("mission_runs.id"), nullable=False),
            sa.Column("decision_type", sa.String(64), nullable=False),
            sa.Column("decision", sa.Text(), nullable=False, server_default=""),
            sa.Column("reason_summary", sa.Text(), nullable=False, server_default=""),
            sa.Column("source_refs_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("made_by", sa.String(32), nullable=False, server_default="supervisor"),
            sa.Column("made_by_user_id", sa.String(64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    _index(bind, "ix_mission_decisions_mission_run_id", "mission_decisions", ["mission_run_id"])

    if not inspector.has_table("mission_conflicts"):
        op.create_table(
            "mission_conflicts",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_run_id", sa.String(96), sa.ForeignKey("mission_runs.id"), nullable=False),
            sa.Column("project_id", sa.String(64), sa.ForeignKey("projects.id"), nullable=False),
            sa.Column("source_a_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("source_b_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("conflict_type", sa.String(64), nullable=False),
            sa.Column("resolution", sa.Text(), nullable=True),
            sa.Column("resolved_by", sa.String(32), nullable=True),
            sa.Column("resolved_by_user_id", sa.String(64), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="open"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    _index(bind, "ix_mission_conflicts_mission_run_id", "mission_conflicts", ["mission_run_id"])
    _index(bind, "ix_mission_conflicts_project_id", "mission_conflicts", ["project_id"])
    _index(bind, "ix_mission_conflicts_status", "mission_conflicts", ["status"])

    if not inspector.has_table("mission_artifacts"):
        op.create_table(
            "mission_artifacts",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_run_id", sa.String(96), sa.ForeignKey("mission_runs.id"), nullable=False),
            sa.Column("project_id", sa.String(64), sa.ForeignKey("projects.id"), nullable=False),
            sa.Column("artifact_type", sa.String(64), nullable=False),
            sa.Column("artifact_ref_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("source_runtime", sa.String(32), nullable=False, server_default="mission"),
            sa.Column("source_run_id", sa.String(96), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    _index(bind, "ix_mission_artifacts_mission_run_id", "mission_artifacts", ["mission_run_id"])
    _index(bind, "ix_mission_artifacts_project_id", "mission_artifacts", ["project_id"])
    _index(bind, "ix_mission_artifacts_source_run_id", "mission_artifacts", ["source_run_id"])

    if not inspector.has_table("mission_confirmations"):
        op.create_table(
            "mission_confirmations",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_run_id", sa.String(96), sa.ForeignKey("mission_runs.id"), nullable=False),
            sa.Column("step_id", sa.String(96), nullable=True),
            sa.Column("confirmation_type", sa.String(64), nullable=False, server_default="mission"),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("payload_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("snapshot_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolved_by", sa.String(64), nullable=True),
            sa.Column("decision", sa.String(32), nullable=True),
            sa.Column("comment", sa.Text(), nullable=True),
        )
    _index(bind, "ix_mission_confirmations_mission_run_id", "mission_confirmations", ["mission_run_id"])
    _index(bind, "ix_mission_confirmations_step_id", "mission_confirmations", ["step_id"])
    _index(bind, "ix_mission_confirmations_status", "mission_confirmations", ["status"])

    if not inspector.has_table("mission_events"):
        op.create_table(
            "mission_events",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_run_id", sa.String(96), sa.ForeignKey("mission_runs.id"), nullable=False),
            sa.Column("sequence", sa.Integer(), nullable=False),
            sa.Column("event_type", sa.String(96), nullable=False),
            sa.Column("data_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    _index(bind, "ix_mission_events_mission_run_id", "mission_events", ["mission_run_id"])
    _index(bind, "uq_mission_events_run_sequence", "mission_events", ["mission_run_id", "sequence"], unique=True)

    if not inspector.has_table("mission_cost_records"):
        op.create_table(
            "mission_cost_records",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("mission_run_id", sa.String(96), sa.ForeignKey("mission_runs.id"), nullable=False),
            sa.Column("step_run_id", sa.String(96), nullable=True),
            sa.Column("delegation_id", sa.String(96), nullable=True),
            sa.Column("agent_id", sa.String(64), nullable=False, server_default="supervisor"),
            sa.Column("model", sa.String(128), nullable=True),
            sa.Column("llm_call", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("tool_id", sa.String(255), nullable=True),
            sa.Column("execution_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("workflow_runs", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("mcp_executions", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("report_runs", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    _index(bind, "ix_mission_cost_records_mission_run_id", "mission_cost_records", ["mission_run_id"])
    _index(bind, "ix_mission_cost_records_step_run_id", "mission_cost_records", ["step_run_id"])
    _index(bind, "ix_mission_cost_records_delegation_id", "mission_cost_records", ["delegation_id"])


def downgrade() -> None:
    for table in (
        "mission_cost_records",
        "mission_events",
        "mission_confirmations",
        "mission_artifacts",
        "mission_conflicts",
        "mission_decisions",
        "mission_evidence",
        "mission_context_items",
        "mission_delegations",
        "mission_step_runs",
        "mission_steps",
        "mission_runs",
        "missions",
    ):
        if sa.inspect(op.get_bind()).has_table(table):
            op.drop_table(table)
