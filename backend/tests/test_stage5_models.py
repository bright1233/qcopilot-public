from app.db.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgePipelineRun,
    KnowledgeVersion,
)


def test_stage5_knowledge_tables_expose_required_fields() -> None:
    assert {
        "scope_type",
        "project_id",
        "status",
        "embedding_model",
        "embedding_dimension",
        "retrieval_config_json",
        "chunk_config_json",
        "pipeline_config_json",
        "published_version",
    } <= set(KnowledgeBase.__table__.columns.keys())
    assert {
        "knowledge_base_id",
        "version",
        "pipeline_version",
        "embedding_version",
        "status",
    } <= set(KnowledgeVersion.__table__.columns.keys())
    assert {
        "file_hash",
        "page_count",
        "parser_type",
        "pipeline_version",
        "status",
        "metadata_json",
    } <= set(KnowledgeDocument.__table__.columns.keys())
    assert {
        "parent_chunk_id",
        "chunk_type",
        "content",
        "contextualized_content",
        "page_start",
        "page_end",
        "source_element_ids",
        "embedding_status",
        "fts_status",
        "content_hash",
        "embedding_v2",
    } <= set(KnowledgeChunk.__table__.columns.keys())
    assert {
        "knowledge_base_id",
        "document_id",
        "pipeline_version",
        "current_stage",
        "progress",
        "metrics_json",
        "status",
    } <= set(KnowledgePipelineRun.__table__.columns.keys())


def test_stage5_models_keep_version_and_file_hash_indexes() -> None:
    version_indexes = {index.name for index in KnowledgeVersion.__table__.indexes}
    document_indexes = {index.name for index in KnowledgeDocument.__table__.indexes}
    assert "ix_knowledge_versions_base_version" in version_indexes
    assert "ix_knowledge_documents_base_hash" in document_indexes
