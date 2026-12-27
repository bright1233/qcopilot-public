"""Stage 7 Report Agent domain and provenance tables."""

# Migration declarations are intentionally verbose; keep the DDL readable.
# ruff: noqa: E501

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20260816_05"
down_revision: str | None = "20260816_04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json(default: str) -> sa.TextClause:
    return sa.text(f"'{default}'")


def _create_index_if_missing(bind, name: str, table: str, columns: list[str], unique: bool = False) -> None:
    inspector = sa.inspect(bind)
    if name not in {item["name"] for item in inspector.get_indexes(table)}:
        op.create_index(name, table, columns, unique=unique)


def _create_reports(bind) -> None:
    inspector = sa.inspect(bind)
    if not inspector.has_table("reports"):
        op.create_table(
            "reports",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(255), nullable=False, server_default=""),
            sa.Column("project_id", sa.String(64), nullable=False, server_default="project_001"),
            sa.Column("report_type", sa.String(64), nullable=False, server_default="custom"),
            sa.Column("template_id", sa.String(64), nullable=True),
            sa.Column("template_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("title", sa.String(512), nullable=False, server_default=""),
            sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
            sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    else:
        existing = {column["name"] for column in inspector.get_columns("reports")}
        additions = {
            "project_id": sa.Column("project_id", sa.String(64), nullable=False, server_default="project_001"),
            "report_type": sa.Column("report_type", sa.String(64), nullable=False, server_default="custom"),
            "template_id": sa.Column("template_id", sa.String(64), nullable=True),
            "template_version": sa.Column("template_version", sa.Integer(), nullable=False, server_default="1"),
            "title": sa.Column("title", sa.String(512), nullable=False, server_default=""),
            "current_version": sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
            "created_by": sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            "created_at": sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            "updated_at": sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        }
        for name, column in additions.items():
            if name not in existing:
                op.add_column("reports", column)
    _create_index_if_missing(bind, "ix_reports_project_id", "reports", ["project_id"])
    _create_index_if_missing(bind, "ix_reports_report_type", "reports", ["report_type"])
    _create_index_if_missing(bind, "ix_reports_template_id", "reports", ["template_id"])
    _create_index_if_missing(bind, "ix_reports_status", "reports", ["status"])


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    _create_reports(bind)

    if not inspector.has_table("report_types"):
        op.create_table(
            "report_types",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("required_sections_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("optional_sections_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("required_source_categories_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("required_validators_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("default_template_id", sa.String(64), nullable=True),
            sa.Column("source_priority_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("status", sa.String(32), nullable=False, server_default="active"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    _create_index_if_missing(bind, "ix_report_types_status", "report_types", ["status"])

    if not inspector.has_table("report_templates"):
        op.create_table(
            "report_templates",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("project_id", sa.String(64), nullable=True),
            sa.Column("organization_id", sa.String(64), nullable=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("report_type", sa.String(64), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("scope_type", sa.String(32), nullable=False, server_default="system"),
            sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
            sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    _create_index_if_missing(bind, "ix_report_templates_project_id", "report_templates", ["project_id"])
    _create_index_if_missing(bind, "ix_report_templates_organization_id", "report_templates", ["organization_id"])
    _create_index_if_missing(bind, "ix_report_templates_report_type", "report_templates", ["report_type"])
    _create_index_if_missing(bind, "ix_report_templates_scope_type", "report_templates", ["scope_type"])
    _create_index_if_missing(bind, "ix_report_templates_status", "report_templates", ["status"])

    if not inspector.has_table("report_template_versions"):
        op.create_table(
            "report_template_versions",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("template_id", sa.String(64), sa.ForeignKey("report_templates.id"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("source_file_id", sa.String(128), nullable=True),
            sa.Column("definition_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("style_snapshot_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("published", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.UniqueConstraint("template_id", "version", name="uq_report_template_versions_template_version"),
        )
    _create_index_if_missing(bind, "ix_report_template_versions_template_id", "report_template_versions", ["template_id"])
    _create_index_if_missing(bind, "ix_report_template_versions_published", "report_template_versions", ["published"])

    if not inspector.has_table("report_template_assets"):
        op.create_table(
            "report_template_assets",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("template_version_id", sa.String(96), sa.ForeignKey("report_template_versions.id"), nullable=False),
            sa.Column("asset_type", sa.String(32), nullable=False),
            sa.Column("file_id", sa.String(128), nullable=True),
            sa.Column("artifact_id", sa.String(96), nullable=True),
            sa.Column("storage_uri", sa.String(1024), nullable=True),
            sa.Column("checksum", sa.String(128), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    _create_index_if_missing(bind, "ix_report_template_assets_template_version_id", "report_template_assets", ["template_version_id"])

    if not inspector.has_table("report_versions"):
        op.create_table(
            "report_versions",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_id", sa.String(64), sa.ForeignKey("reports.id"), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False),
            sa.Column("template_version", sa.Integer(), nullable=False),
            sa.Column("plan_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("content_snapshot_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("source_snapshot_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("provenance_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
            sa.UniqueConstraint("report_id", "version", name="uq_report_versions_report_version"),
        )
    _create_index_if_missing(bind, "ix_report_versions_report_id", "report_versions", ["report_id"])
    _create_index_if_missing(bind, "ix_report_versions_status", "report_versions", ["status"])

    if not inspector.has_table("report_runs"):
        op.create_table(
            "report_runs",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_id", sa.String(64), sa.ForeignKey("reports.id"), nullable=False),
            sa.Column("report_version", sa.Integer(), nullable=False),
            sa.Column("report_version_id", sa.String(96), sa.ForeignKey("report_versions.id"), nullable=True),
            sa.Column("project_id", sa.String(64), nullable=False),
            sa.Column("task_id", sa.String(64), nullable=True),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("progress", sa.Float(), nullable=False, server_default="0"),
            sa.Column("current_stage", sa.String(64), nullable=False, server_default="pending"),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("input_snapshot_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("output_artifacts_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("error_code", sa.String(128), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
            sa.Column("pause_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("worker_task_id", sa.String(128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    for name, columns in {
        "ix_report_runs_report_id": ["report_id"],
        "ix_report_runs_report_version_id": ["report_version_id"],
        "ix_report_runs_project_id": ["project_id"],
        "ix_report_runs_task_id": ["task_id"],
        "ix_report_runs_status": ["status"],
    }.items():
        _create_index_if_missing(bind, name, "report_runs", columns)

    if not inspector.has_table("report_sections"):
        op.create_table(
            "report_sections",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_version_id", sa.String(96), sa.ForeignKey("report_versions.id"), nullable=False),
            sa.Column("section_key", sa.String(128), nullable=False),
            sa.Column("parent_section_key", sa.String(128), nullable=True),
            sa.Column("title", sa.String(512), nullable=False),
            sa.Column("level", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("generation_mode", sa.String(32), nullable=False, server_default="generated"),
            sa.Column("required_sources_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("required_artifacts_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("required_tables_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("content_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("content_text", sa.Text(), nullable=False, server_default=""),
            sa.Column("manual_override", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("validation_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.UniqueConstraint("report_version_id", "section_key", name="uq_report_sections_version_key"),
        )
    _create_index_if_missing(bind, "ix_report_sections_report_version_id", "report_sections", ["report_version_id"])
    _create_index_if_missing(bind, "ix_report_sections_status", "report_sections", ["status"])

    if not inspector.has_table("report_section_runs"):
        op.create_table(
            "report_section_runs",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_run_id", sa.String(96), sa.ForeignKey("report_runs.id"), nullable=False),
            sa.Column("report_section_id", sa.String(96), sa.ForeignKey("report_sections.id"), nullable=False),
            sa.Column("section_key", sa.String(128), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("progress", sa.Float(), nullable=False, server_default="0"),
            sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("input_snapshot_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("output_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("error_code", sa.String(128), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("worker_task_id", sa.String(128), nullable=True),
            sa.UniqueConstraint("report_run_id", "section_key", "attempt", name="uq_report_section_runs_run_section_attempt"),
        )
    for name, columns in {
        "ix_report_section_runs_report_run_id": ["report_run_id"],
        "ix_report_section_runs_report_section_id": ["report_section_id"],
        "ix_report_section_runs_status": ["status"],
    }.items():
        _create_index_if_missing(bind, name, "report_section_runs", columns)

    if not inspector.has_table("report_facts"):
        op.create_table(
            "report_facts",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_version_id", sa.String(96), sa.ForeignKey("report_versions.id"), nullable=False),
            sa.Column("section_id", sa.String(96), nullable=True),
            sa.Column("fact_key", sa.String(255), nullable=False),
            sa.Column("value_json", sa.JSON(), nullable=False),
            sa.Column("unit", sa.String(64), nullable=True),
            sa.Column("value_type", sa.String(64), nullable=False),
            sa.Column("source_type", sa.String(64), nullable=False),
            sa.Column("source_ref_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("confidence_class", sa.String(32), nullable=False, server_default="verified"),
            sa.Column("validated", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("validation_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    for name, columns in {
        "ix_report_facts_report_version_id": ["report_version_id"],
        "ix_report_facts_section_id": ["section_id"],
        "ix_report_facts_fact_key": ["fact_key"],
        "ix_report_facts_source_type": ["source_type"],
        "ix_report_facts_validated": ["validated"],
    }.items():
        _create_index_if_missing(bind, name, "report_facts", columns)

    if not inspector.has_table("report_claims"):
        op.create_table(
            "report_claims",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_version_id", sa.String(96), sa.ForeignKey("report_versions.id"), nullable=False),
            sa.Column("section_id", sa.String(96), nullable=False),
            sa.Column("claim_type", sa.String(32), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("source_refs_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("validation_status", sa.String(32), nullable=False, server_default="pending"),
            sa.Column("validation_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    for name, columns in {
        "ix_report_claims_report_version_id": ["report_version_id"],
        "ix_report_claims_section_id": ["section_id"],
        "ix_report_claims_claim_type": ["claim_type"],
        "ix_report_claims_validation_status": ["validation_status"],
    }.items():
        _create_index_if_missing(bind, name, "report_claims", columns)

    if not inspector.has_table("report_citations"):
        op.create_table(
            "report_citations",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_version_id", sa.String(96), sa.ForeignKey("report_versions.id"), nullable=False),
            sa.Column("section_id", sa.String(96), nullable=False),
            sa.Column("citation_id", sa.String(128), nullable=False),
            sa.Column("document_id", sa.String(128), nullable=False),
            sa.Column("document_title", sa.String(512), nullable=False),
            sa.Column("page_start", sa.Integer(), nullable=True),
            sa.Column("page_end", sa.Integer(), nullable=True),
            sa.Column("chunk_id", sa.String(128), nullable=True),
            sa.Column("evidence_id", sa.String(128), nullable=True),
            sa.Column("source_version", sa.String(128), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    for name, columns in {
        "ix_report_citations_report_version_id": ["report_version_id"],
        "ix_report_citations_section_id": ["section_id"],
        "ix_report_citations_citation_id": ["citation_id"],
    }.items():
        _create_index_if_missing(bind, name, "report_citations", columns)

    if not inspector.has_table("report_figures"):
        op.create_table(
            "report_figures",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_version_id", sa.String(96), sa.ForeignKey("report_versions.id"), nullable=False),
            sa.Column("figure_key", sa.String(128), nullable=False),
            sa.Column("title", sa.String(512), nullable=False, server_default=""),
            sa.Column("caption", sa.Text(), nullable=False, server_default=""),
            sa.Column("source_type", sa.String(64), nullable=False),
            sa.Column("source_artifact_id", sa.String(96), nullable=True),
            sa.Column("source_file_id", sa.String(128), nullable=True),
            sa.Column("image_artifact_id", sa.String(96), nullable=False),
            sa.Column("section_key", sa.String(128), nullable=False),
            sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("width", sa.Float(), nullable=True),
            sa.Column("height", sa.Float(), nullable=True),
            sa.Column("provenance_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        )
    for name, columns in {
        "ix_report_figures_report_version_id": ["report_version_id"],
        "ix_report_figures_section_key": ["section_key"],
    }.items():
        _create_index_if_missing(bind, name, "report_figures", columns)

    if not inspector.has_table("report_tables"):
        op.create_table(
            "report_tables",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_version_id", sa.String(96), sa.ForeignKey("report_versions.id"), nullable=False),
            sa.Column("table_key", sa.String(128), nullable=False),
            sa.Column("title", sa.String(512), nullable=False, server_default=""),
            sa.Column("caption", sa.Text(), nullable=False, server_default=""),
            sa.Column("columns_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("rows_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("source_refs_json", sa.JSON(), nullable=False, server_default=_json("[]")),
            sa.Column("section_key", sa.String(128), nullable=False),
            sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("validation_json", sa.JSON(), nullable=False, server_default=_json("{}")),
        )
    for name, columns in {
        "ix_report_tables_report_version_id": ["report_version_id"],
        "ix_report_tables_section_key": ["section_key"],
    }.items():
        _create_index_if_missing(bind, name, "report_tables", columns)

    if not inspector.has_table("report_artifacts"):
        op.create_table(
            "report_artifacts",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_run_id", sa.String(96), sa.ForeignKey("report_runs.id"), nullable=False),
            sa.Column("report_version_id", sa.String(96), sa.ForeignKey("report_versions.id"), nullable=False),
            sa.Column("artifact_id", sa.String(96), nullable=False),
            sa.Column("artifact_type", sa.String(64), nullable=False),
            sa.Column("format", sa.String(32), nullable=False),
            sa.Column("storage_uri", sa.String(1024), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="healthy"),
            sa.Column("temporary", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("provenance_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        )
    for name, columns in {
        "ix_report_artifacts_report_run_id": ["report_run_id"],
        "ix_report_artifacts_report_version_id": ["report_version_id"],
        "ix_report_artifacts_artifact_id": ["artifact_id"],
        "ix_report_artifacts_status": ["status"],
    }.items():
        _create_index_if_missing(bind, name, "report_artifacts", columns)

    if not inspector.has_table("report_events"):
        op.create_table(
            "report_events",
            sa.Column("id", sa.String(96), primary_key=True),
            sa.Column("report_run_id", sa.String(96), sa.ForeignKey("report_runs.id"), nullable=False),
            sa.Column("task_id", sa.String(64), nullable=True),
            sa.Column("sequence", sa.Integer(), nullable=False),
            sa.Column("event_type", sa.String(96), nullable=False),
            sa.Column("data_json", sa.JSON(), nullable=False, server_default=_json("{}")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.UniqueConstraint("report_run_id", "sequence", name="uq_report_events_run_sequence"),
        )
    for name, columns in {
        "ix_report_events_report_run_id": ["report_run_id"],
        "ix_report_events_task_id": ["task_id"],
    }.items():
        _create_index_if_missing(bind, name, "report_events", columns)


def downgrade() -> None:
    for table in (
        "report_events",
        "report_artifacts",
        "report_tables",
        "report_figures",
        "report_citations",
        "report_claims",
        "report_facts",
        "report_section_runs",
        "report_sections",
        "report_runs",
        "report_versions",
        "report_template_assets",
        "report_template_versions",
        "report_templates",
        "report_types",
    ):
        op.drop_table(table)
