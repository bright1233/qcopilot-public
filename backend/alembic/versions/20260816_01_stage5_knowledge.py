"""Stage 5 knowledge base, document, chunk and pipeline metadata."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20260816_01"
down_revision: str | None = "20260815_02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json_default(value: str) -> sa.TextClause:
    return sa.text(f"'{value}'")


def upgrade() -> None:
    # knowledge_bases existed as a small Stage 2 compatibility table. Keep its
    # original columns and extend it in place so existing callers remain valid.
    # The actual Stage 3.5 database did not always contain that table because
    # the endpoint was still Mock-backed, so create it when it is absent.
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("knowledge_bases"):
        op.create_table(
            "knowledge_bases",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("document_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("scope_type", sa.String(32), nullable=False, server_default="project"),
            sa.Column("project_id", sa.String(64)),
            sa.Column("organization_id", sa.String(64)),
            sa.Column("owner_id", sa.String(64)),
            sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
            sa.Column("embedding_provider", sa.String(64)),
            sa.Column("embedding_model", sa.String(128)),
            sa.Column("embedding_dimension", sa.Integer()),
            sa.Column("embedding_version", sa.String(64)),
            sa.Column("rerank_provider", sa.String(64)),
            sa.Column("rerank_model", sa.String(128)),
            sa.Column("retrieval_config_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
            sa.Column("chunk_config_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
            sa.Column("pipeline_config_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
            sa.Column("published_version", sa.String(64)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    else:
        for column in (
            sa.Column("scope_type", sa.String(32), nullable=False, server_default="project"),
            sa.Column("project_id", sa.String(64)),
            sa.Column("organization_id", sa.String(64)),
            sa.Column("owner_id", sa.String(64)),
            sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
            sa.Column("embedding_provider", sa.String(64)),
            sa.Column("embedding_model", sa.String(128)),
            sa.Column("embedding_dimension", sa.Integer()),
            sa.Column("embedding_version", sa.String(64)),
            sa.Column("rerank_provider", sa.String(64)),
            sa.Column("rerank_model", sa.String(128)),
            sa.Column("retrieval_config_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
            sa.Column("chunk_config_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
            sa.Column("pipeline_config_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
            sa.Column("published_version", sa.String(64)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        ):
            op.add_column("knowledge_bases", column)
    op.create_index("ix_knowledge_bases_project_id", "knowledge_bases", ["project_id"])
    op.create_index("ix_knowledge_bases_organization_id", "knowledge_bases", ["organization_id"])
    op.create_index("ix_knowledge_bases_owner_id", "knowledge_bases", ["owner_id"])
    op.create_index("ix_knowledge_bases_status", "knowledge_bases", ["status"])

    op.create_table(
        "knowledge_versions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), nullable=False),
        sa.Column("version", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="building"),
        sa.Column("pipeline_version", sa.String(64), nullable=False, server_default="v1"),
        sa.Column("parser_version", sa.String(64), nullable=False, server_default="v1"),
        sa.Column("chunk_version", sa.String(64), nullable=False, server_default="v1"),
        sa.Column("metadata_version", sa.String(64), nullable=False, server_default="v1"),
        sa.Column("embedding_version", sa.String(64)),
        sa.Column("index_version", sa.String(64), nullable=False, server_default="v1"),
        sa.Column("metrics_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("knowledge_base_id", "version", name="uq_knowledge_versions_base_version"),
    )
    op.create_index("ix_knowledge_versions_knowledge_base_id", "knowledge_versions", ["knowledge_base_id"])
    op.create_index("ix_knowledge_versions_status", "knowledge_versions", ["status"])

    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), nullable=False),
        sa.Column("project_id", sa.String(64)),
        sa.Column("file_id", sa.String(128), nullable=False),
        sa.Column("file_name", sa.String(512), nullable=False),
        sa.Column("file_type", sa.String(32), nullable=False),
        sa.Column("mime_type", sa.String(128)),
        sa.Column("file_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_hash", sa.String(128), nullable=False),
        sa.Column("title", sa.String(512), nullable=False, server_default=""),
        sa.Column("document_type", sa.String(128)),
        sa.Column("language", sa.String(32), nullable=False, server_default="zh-CN"),
        sa.Column("parser_type", sa.String(64)),
        sa.Column("parser_version", sa.String(64)),
        sa.Column("pipeline_version", sa.String(64)),
        sa.Column("page_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(32), nullable=False, server_default="uploaded"),
        sa.Column("error_code", sa.String(128)),
        sa.Column("error_message", sa.Text()),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("indexed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_knowledge_documents_knowledge_base_id", "knowledge_documents", ["knowledge_base_id"])
    op.create_index("ix_knowledge_documents_project_id", "knowledge_documents", ["project_id"])
    op.create_index("ix_knowledge_documents_file_id", "knowledge_documents", ["file_id"])
    op.create_index("ix_knowledge_documents_file_hash", "knowledge_documents", ["file_hash"])
    op.create_index("ix_knowledge_documents_status", "knowledge_documents", ["status"])
    op.create_index(
        "ix_knowledge_documents_base_hash",
        "knowledge_documents",
        ["knowledge_base_id", "file_hash"],
    )

    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.String(96), primary_key=True),
        sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), nullable=False),
        sa.Column("document_id", sa.String(64), sa.ForeignKey("knowledge_documents.id"), nullable=False),
        sa.Column("knowledge_version_id", sa.String(64), sa.ForeignKey("knowledge_versions.id")),
        sa.Column("parent_chunk_id", sa.String(96), sa.ForeignKey("knowledge_chunks.id")),
        sa.Column("chunk_type", sa.String(40), nullable=False, server_default="text_chunk"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("contextualized_content", sa.Text(), nullable=False, server_default=""),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("heading_path", sa.JSON(), nullable=False, server_default=_json_default("[]")),
        sa.Column("page_start", sa.Integer()),
        sa.Column("page_end", sa.Integer()),
        sa.Column("source_element_ids", sa.JSON(), nullable=False, server_default=_json_default("[]")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
        sa.Column("embedding_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("fts_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("embedding_version", sa.String(64)),
        sa.Column("embedded_at", sa.DateTime(timezone=True)),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_knowledge_chunks_knowledge_base_id", "knowledge_chunks", ["knowledge_base_id"])
    op.create_index("ix_knowledge_chunks_document_id", "knowledge_chunks", ["document_id"])
    op.create_index("ix_knowledge_chunks_knowledge_version_id", "knowledge_chunks", ["knowledge_version_id"])
    op.create_index("ix_knowledge_chunks_parent_chunk_id", "knowledge_chunks", ["parent_chunk_id"])
    op.create_index("ix_knowledge_chunks_embedding_status", "knowledge_chunks", ["embedding_status"])
    op.create_index("ix_knowledge_chunks_fts_status", "knowledge_chunks", ["fts_status"])
    op.create_index("ix_knowledge_chunks_content_hash", "knowledge_chunks", ["content_hash"])
    op.create_index(
        "ix_knowledge_chunks_version_document",
        "knowledge_chunks",
        ["knowledge_version_id", "document_id"],
    )

    op.create_table(
        "knowledge_pipeline_runs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("knowledge_base_id", sa.String(64), sa.ForeignKey("knowledge_bases.id"), nullable=False),
        sa.Column("document_id", sa.String(64), sa.ForeignKey("knowledge_documents.id")),
        sa.Column("knowledge_version_id", sa.String(64), sa.ForeignKey("knowledge_versions.id")),
        sa.Column("pipeline_version", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="running"),
        sa.Column("current_stage", sa.String(64), nullable=False, server_default="source"),
        sa.Column("progress", sa.Float(), nullable=False, server_default="0"),
        sa.Column("parameters_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
        sa.Column("metrics_json", sa.JSON(), nullable=False, server_default=_json_default("{}")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String(128)),
        sa.Column("error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_knowledge_pipeline_runs_knowledge_base_id", "knowledge_pipeline_runs", ["knowledge_base_id"])
    op.create_index("ix_knowledge_pipeline_runs_document_id", "knowledge_pipeline_runs", ["document_id"])
    op.create_index("ix_knowledge_pipeline_runs_knowledge_version_id", "knowledge_pipeline_runs", ["knowledge_version_id"])
    op.create_index("ix_knowledge_pipeline_runs_status", "knowledge_pipeline_runs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_knowledge_pipeline_runs_status", table_name="knowledge_pipeline_runs")
    op.drop_index("ix_knowledge_pipeline_runs_knowledge_version_id", table_name="knowledge_pipeline_runs")
    op.drop_index("ix_knowledge_pipeline_runs_document_id", table_name="knowledge_pipeline_runs")
    op.drop_index("ix_knowledge_pipeline_runs_knowledge_base_id", table_name="knowledge_pipeline_runs")
    op.drop_table("knowledge_pipeline_runs")

    op.drop_index("ix_knowledge_chunks_version_document", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_content_hash", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_fts_status", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_embedding_status", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_parent_chunk_id", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_knowledge_version_id", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_document_id", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_knowledge_base_id", table_name="knowledge_chunks")
    op.drop_table("knowledge_chunks")

    op.drop_index("ix_knowledge_documents_base_hash", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_status", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_file_hash", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_file_id", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_project_id", table_name="knowledge_documents")
    op.drop_index("ix_knowledge_documents_knowledge_base_id", table_name="knowledge_documents")
    op.drop_table("knowledge_documents")

    op.drop_index("ix_knowledge_versions_status", table_name="knowledge_versions")
    op.drop_index("ix_knowledge_versions_knowledge_base_id", table_name="knowledge_versions")
    op.drop_table("knowledge_versions")

    op.drop_index("ix_knowledge_bases_status", table_name="knowledge_bases")
    op.drop_index("ix_knowledge_bases_owner_id", table_name="knowledge_bases")
    op.drop_index("ix_knowledge_bases_organization_id", table_name="knowledge_bases")
    op.drop_index("ix_knowledge_bases_project_id", table_name="knowledge_bases")
    for name in (
        "updated_at",
        "created_at",
        "published_version",
        "pipeline_config_json",
        "chunk_config_json",
        "retrieval_config_json",
        "rerank_model",
        "rerank_provider",
        "embedding_version",
        "embedding_dimension",
        "embedding_model",
        "embedding_provider",
        "status",
        "owner_id",
        "organization_id",
        "project_id",
        "scope_type",
    ):
        op.drop_column("knowledge_bases", name)
