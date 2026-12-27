from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

from ._base import PgVectorType, TSVectorType


class KnowledgeBase(Base):
    __tablename__ = "knowledge_bases"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    document_count: Mapped[int] = mapped_column(Integer, default=0)
    scope_type: Mapped[str] = mapped_column(String(32), default="project")
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    organization_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    owner_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    maintainer_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)
    provider: Mapped[str] = mapped_column(String(32), default="internal")
    permission: Mapped[str] = mapped_column(String(32), default="only_me", index=True)
    indexing_technique: Mapped[str | None] = mapped_column(String(32), nullable=True)
    doc_form: Mapped[str | None] = mapped_column(String(32), nullable=True)
    data_source_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pipeline_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    icon_info_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    summary_index_setting_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    built_in_field_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    embedding_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    embedding_dimension: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rerank_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rerank_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    retrieval_config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    chunk_config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    pipeline_config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    published_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class KnowledgeVersion(Base):
    __tablename__ = "knowledge_versions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_bases.id"), index=True
    )
    version: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="building", index=True)
    pipeline_version: Mapped[str] = mapped_column(String(64), default="v1")
    parser_version: Mapped[str] = mapped_column(String(64), default="v1")
    chunk_version: Mapped[str] = mapped_column(String(64), default="v1")
    metadata_version: Mapped[str] = mapped_column(String(64), default="v1")
    embedding_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    index_version: Mapped[str] = mapped_column(String(64), default="v1")
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index(
            "ix_knowledge_versions_base_version",
            "knowledge_base_id",
            "version",
            unique=True,
        ),
    )


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_bases.id"), index=True
    )
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    position: Mapped[int] = mapped_column(Integer, default=1)
    batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    file_id: Mapped[str] = mapped_column(String(128), index=True)
    file_name: Mapped[str] = mapped_column(String(512))
    file_type: Mapped[str] = mapped_column(String(32))
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_size: Mapped[int] = mapped_column(Integer, default=0)
    file_hash: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(String(512), default="")
    document_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    language: Mapped[str] = mapped_column(String(32), default="zh-CN")
    parser_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pipeline_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="uploaded", index=True)
    display_status: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    data_source_type: Mapped[str] = mapped_column(String(64), default="file")
    data_source_info_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processing_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    parsing_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cleaning_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    splitting_completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    indexing_latency: Mapped[float | None] = mapped_column(Float, nullable=True)

    __table_args__ = (
        Index(
            "ix_knowledge_documents_base_hash",
            "knowledge_base_id",
            "file_hash",
        ),
    )


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_bases.id"), index=True
    )
    document_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_documents.id"), index=True
    )
    knowledge_version_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("knowledge_versions.id"), nullable=True, index=True
    )
    parent_chunk_id: Mapped[str | None] = mapped_column(
        String(96), ForeignKey("knowledge_chunks.id"), nullable=True, index=True
    )
    position: Mapped[int] = mapped_column(Integer, default=1)
    chunk_type: Mapped[str] = mapped_column(String(40), default="text_chunk")
    content: Mapped[str] = mapped_column(Text)
    contextualized_content: Mapped[str] = mapped_column(Text, default="")
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    heading_path: Mapped[list[Any]] = mapped_column(JSON, default=list)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_element_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    keywords_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    embedding_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    fts_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    embedding_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    embedding: Mapped[list[float] | None] = mapped_column(PgVectorType(128), nullable=True)
    embedding_v2: Mapped[list[float] | None] = mapped_column(
        PgVectorType(1024), nullable=True
    )
    fts_document: Mapped[str | None] = mapped_column(TSVectorType(), nullable=True)
    embedded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "ix_knowledge_chunks_version_document",
            "knowledge_version_id",
            "document_id",
        ),
    )


class KnowledgeIndexMetadata(Base):
    __tablename__ = "knowledge_index_metadata"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_bases.id"), index=True
    )
    knowledge_version_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_versions.id"), index=True
    )
    index_kind: Mapped[str] = mapped_column(String(32))
    index_name: Mapped[str] = mapped_column(String(128))
    dimension: Mapped[int] = mapped_column(Integer)
    metric: Mapped[str] = mapped_column(String(32), default="cosine")
    index_type: Mapped[str] = mapped_column(String(32), default="hnsw")
    status: Mapped[str] = mapped_column(String(32), default="ready", index=True)
    parameters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class KnowledgePipelineRun(Base):
    __tablename__ = "knowledge_pipeline_runs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_bases.id"), index=True
    )
    document_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("knowledge_documents.id"), nullable=True, index=True
    )
    knowledge_version_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("knowledge_versions.id"), nullable=True, index=True
    )
    pipeline_version: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="running", index=True)
    current_stage: Mapped[str] = mapped_column(String(64), default="source")
    progress: Mapped[float] = mapped_column(Float, default=0)
    parameters_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class KnowledgeDatasetMember(Base):
    __tablename__ = "knowledge_dataset_members"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_bases.id"), index=True
    )
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    role: Mapped[str] = mapped_column(String(32), default="viewer")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "uq_knowledge_dataset_members_base_user",
            "knowledge_base_id",
            "user_id",
            unique=True,
        ),
    )


class KnowledgeTag(Base):
    __tablename__ = "knowledge_tags"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("uq_knowledge_tags_project_name", "project_id", "name", unique=True),
    )


class KnowledgeTagBinding(Base):
    __tablename__ = "knowledge_tag_bindings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_bases.id"), index=True
    )
    tag_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_tags.id"), index=True
    )

    __table_args__ = (
        Index(
            "uq_knowledge_tag_bindings_base_tag",
            "knowledge_base_id",
            "tag_id",
            unique=True,
        ),
    )


class KnowledgeMetadataField(Base):
    __tablename__ = "knowledge_metadata_fields"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_bases.id"), index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    field_type: Mapped[str] = mapped_column(String(32), default="string")
    description: Mapped[str] = mapped_column(Text, default="")
    built_in: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "uq_knowledge_metadata_fields_base_name",
            "knowledge_base_id",
            "name",
            unique=True,
        ),
    )


class KnowledgeDocumentMetadata(Base):
    __tablename__ = "knowledge_document_metadata"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_bases.id"), index=True
    )
    document_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_documents.id"), index=True
    )
    field_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_metadata_fields.id"), index=True
    )
    value_json: Mapped[Any] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "uq_knowledge_document_metadata_document_field",
            "document_id",
            "field_id",
            unique=True,
        ),
    )


class KnowledgeProcessingJob(Base):
    __tablename__ = "knowledge_processing_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    knowledge_base_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("knowledge_bases.id"), index=True
    )
    document_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("knowledge_documents.id"), nullable=True, index=True
    )
    batch_id: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    stage: Mapped[str] = mapped_column(String(64), default="source")
    progress: Mapped[float] = mapped_column(Float, default=0)
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
