"""Add Dify-shaped dataset, document, segment and governance metadata.

The migration is intentionally additive. Existing QCopilot knowledge IDs and
RAG indexes remain valid while the console/API gains the fields needed for the
Dify-style document lifecycle and administration screens.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "20260905_01"
down_revision: str | None = "20260903_01"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _has_column(bind: sa.Connection, table: str, column: str) -> bool:
    return any(item["name"] == column for item in sa.inspect(bind).get_columns(table))


def _add_column(bind: sa.Connection, table: str, column: sa.Column) -> None:
    if not _has_column(bind, table, column.name):
        op.add_column(table, column)


def _has_index(bind: sa.Connection, table: str, name: str) -> bool:
    return any(item["name"] == name for item in sa.inspect(bind).get_indexes(table))


def upgrade() -> None:
    bind = op.get_bind()

    base_columns = [
        sa.Column("maintainer_id", sa.String(64), nullable=True),
        sa.Column("provider", sa.String(32), nullable=False, server_default="internal"),
        sa.Column("permission", sa.String(32), nullable=False, server_default="only_me"),
        sa.Column("indexing_technique", sa.String(32), nullable=True),
        sa.Column("doc_form", sa.String(32), nullable=True),
        sa.Column("data_source_type", sa.String(64), nullable=True),
        sa.Column("pipeline_id", sa.String(64), nullable=True),
        sa.Column("icon_info_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "summary_index_setting_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("built_in_field_enabled", sa.Boolean(), nullable=False, server_default="false"),
    ]
    for column in base_columns:
        _add_column(bind, "knowledge_bases", column)
    if not _has_index(bind, "knowledge_bases", "ix_knowledge_bases_maintainer_id"):
        op.create_index("ix_knowledge_bases_maintainer_id", "knowledge_bases", ["maintainer_id"])
    if not _has_index(bind, "knowledge_bases", "ix_knowledge_bases_permission"):
        op.create_index("ix_knowledge_bases_permission", "knowledge_bases", ["permission"])

    document_columns = [
        sa.Column("position", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("batch_id", sa.String(64), nullable=True),
        sa.Column("word_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("display_status", sa.String(32), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("is_paused", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("data_source_type", sa.String(64), nullable=False, server_default="file"),
        sa.Column(
            "data_source_info_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("parsing_completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cleaning_completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("splitting_completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("indexing_latency", sa.Float(), nullable=True),
    ]
    for column in document_columns:
        _add_column(bind, "knowledge_documents", column)
    for name, columns in (
        ("ix_knowledge_documents_batch_id", ["batch_id"]),
        ("ix_knowledge_documents_display_status", ["display_status"]),
        ("ix_knowledge_documents_enabled", ["enabled"]),
        ("ix_knowledge_documents_archived", ["archived"]),
    ):
        if not _has_index(bind, "knowledge_documents", name):
            op.create_index(name, "knowledge_documents", columns)

    chunk_columns = [
        sa.Column("position", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("keywords_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
    ]
    for column in chunk_columns:
        _add_column(bind, "knowledge_chunks", column)
    if not _has_index(bind, "knowledge_chunks", "ix_knowledge_chunks_enabled"):
        op.create_index("ix_knowledge_chunks_enabled", "knowledge_chunks", ["enabled"])

    if not sa.inspect(bind).has_table("knowledge_dataset_members"):
        op.create_table(
            "knowledge_dataset_members",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), nullable=False),
            sa.Column("user_id", sa.String(64), nullable=False),
            sa.Column("role", sa.String(32), nullable=False, server_default="viewer"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("knowledge_base_id", "user_id", name="uq_knowledge_dataset_members_base_user"),
        )
        op.create_index("ix_knowledge_dataset_members_knowledge_base_id", "knowledge_dataset_members", ["knowledge_base_id"])
        op.create_index("ix_knowledge_dataset_members_user_id", "knowledge_dataset_members", ["user_id"])

    if not sa.inspect(bind).has_table("knowledge_tags"):
        op.create_table(
            "knowledge_tags",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("project_id", sa.String(64), nullable=False),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("project_id", "name", name="uq_knowledge_tags_project_name"),
        )
        op.create_index("ix_knowledge_tags_project_id", "knowledge_tags", ["project_id"])

    if not sa.inspect(bind).has_table("knowledge_tag_bindings"):
        op.create_table(
            "knowledge_tag_bindings",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), nullable=False),
            sa.Column("tag_id", sa.String(64), sa.ForeignKey("knowledge_tags.id"), nullable=False),
            sa.UniqueConstraint("knowledge_base_id", "tag_id", name="uq_knowledge_tag_bindings_base_tag"),
        )
        op.create_index("ix_knowledge_tag_bindings_knowledge_base_id", "knowledge_tag_bindings", ["knowledge_base_id"])
        op.create_index("ix_knowledge_tag_bindings_tag_id", "knowledge_tag_bindings", ["tag_id"])

    if not sa.inspect(bind).has_table("knowledge_metadata_fields"):
        op.create_table(
            "knowledge_metadata_fields",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), nullable=False),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("field_type", sa.String(32), nullable=False, server_default="string"),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("built_in", sa.Boolean(), nullable=False, server_default="false"),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("knowledge_base_id", "name", name="uq_knowledge_metadata_fields_base_name"),
        )
        op.create_index("ix_knowledge_metadata_fields_knowledge_base_id", "knowledge_metadata_fields", ["knowledge_base_id"])

    if not sa.inspect(bind).has_table("knowledge_document_metadata"):
        op.create_table(
            "knowledge_document_metadata",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), nullable=False),
            sa.Column("document_id", sa.String(64), sa.ForeignKey("knowledge_documents.id"), nullable=False),
            sa.Column("field_id", sa.String(64), sa.ForeignKey("knowledge_metadata_fields.id"), nullable=False),
            sa.Column("value_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("document_id", "field_id", name="uq_knowledge_document_metadata_document_field"),
        )
        for name, columns in (
            ("ix_knowledge_document_metadata_knowledge_base_id", ["knowledge_base_id"]),
            ("ix_knowledge_document_metadata_document_id", ["document_id"]),
            ("ix_knowledge_document_metadata_field_id", ["field_id"]),
        ):
            op.create_index(name, "knowledge_document_metadata", columns)

    if not sa.inspect(bind).has_table("knowledge_processing_jobs"):
        op.create_table(
            "knowledge_processing_jobs",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), nullable=False),
            sa.Column("document_id", sa.String(64), sa.ForeignKey("knowledge_documents.id"), nullable=True),
            sa.Column("batch_id", sa.String(64), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="queued"),
            sa.Column("stage", sa.String(64), nullable=False, server_default="source"),
            sa.Column("progress", sa.Float(), nullable=False, server_default="0"),
            sa.Column("error_code", sa.String(128), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        )
        for name, columns in (
            ("ix_knowledge_processing_jobs_knowledge_base_id", ["knowledge_base_id"]),
            ("ix_knowledge_processing_jobs_document_id", ["document_id"]),
            ("ix_knowledge_processing_jobs_batch_id", ["batch_id"]),
            ("ix_knowledge_processing_jobs_status", ["status"]),
        ):
            op.create_index(name, "knowledge_processing_jobs", columns)


def downgrade() -> None:
    bind = op.get_bind()
    for table in (
        "knowledge_processing_jobs",
        "knowledge_document_metadata",
        "knowledge_metadata_fields",
        "knowledge_tag_bindings",
        "knowledge_tags",
        "knowledge_dataset_members",
    ):
        if sa.inspect(bind).has_table(table):
            op.drop_table(table)

    for name, table in (
        ("ix_knowledge_chunks_enabled", "knowledge_chunks"),
        ("ix_knowledge_documents_archived", "knowledge_documents"),
        ("ix_knowledge_documents_enabled", "knowledge_documents"),
        ("ix_knowledge_documents_display_status", "knowledge_documents"),
        ("ix_knowledge_documents_batch_id", "knowledge_documents"),
        ("ix_knowledge_bases_permission", "knowledge_bases"),
        ("ix_knowledge_bases_maintainer_id", "knowledge_bases"),
    ):
        if _has_index(bind, table, name):
            op.drop_index(name, table_name=table)

    for table, columns in (
        (
            "knowledge_chunks",
            ("hit_count", "enabled", "keywords_json", "answer", "position"),
        ),
        (
            "knowledge_documents",
            (
                "indexing_latency",
                "completed_at",
                "splitting_completed_at",
                "cleaning_completed_at",
                "parsing_completed_at",
                "processing_started_at",
                "data_source_info_json",
                "data_source_type",
                "is_paused",
                "archived",
                "enabled",
                "display_status",
                "hit_count",
                "token_count",
                "word_count",
                "batch_id",
                "position",
            ),
        ),
        (
            "knowledge_bases",
            (
                "built_in_field_enabled",
                "summary_index_setting_json",
                "icon_info_json",
                "pipeline_id",
                "data_source_type",
                "doc_form",
                "indexing_technique",
                "permission",
                "provider",
                "maintainer_id",
            ),
        ),
    ):
        for column in columns:
            if _has_column(bind, table, column):
                op.drop_column(table, column)
