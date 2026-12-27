from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import create_engine, text

from app.rag.retrieval.lexical import LexicalRetriever


def test_postgresql_fts_retrieves_exact_identifier_before_cleanup() -> None:
    engine = create_engine("postgresql+psycopg://postgres@localhost:5432/postgres")
    suffix = uuid4().hex[:8]
    kb_id = f"kb-fts-{suffix}"
    doc_id = f"doc-fts-{suffix}"
    version_id = f"ver-fts-{suffix}"
    chunk_id = f"chunk-fts-{suffix}"
    now = datetime.now(UTC)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(
                text(
                    "INSERT INTO knowledge_bases "
                    "(id, name, description, document_count, scope_type, status, "
                    "retrieval_config_json, chunk_config_json, pipeline_config_json, "
                    "created_at, updated_at) "
                    "VALUES (:id, 'FTS test', '', 1, 'project', 'ready', '{}', '{}', '{}', "
                    ":now, :now)"
                ),
                {"id": kb_id, "now": now},
            )
            connection.execute(
                text(
                    "INSERT INTO knowledge_versions "
                    "(id, knowledge_base_id, version, status, created_at) "
                    "VALUES (:id, :kb, 'v1', 'published', :now)"
                ),
                {"id": version_id, "kb": kb_id, "now": now},
            )
            connection.execute(
                text(
                    "INSERT INTO knowledge_documents "
                    "(id, knowledge_base_id, file_id, file_name, file_type, file_hash, "
                    "created_at, updated_at) "
                    "VALUES (:id, :kb, :file, 'fts.pdf', 'pdf', :hash, :now, :now)"
                ),
                {"id": doc_id, "kb": kb_id, "file": f"file-{suffix}", "hash": suffix, "now": now},
            )
            connection.execute(
                text(
                    "INSERT INTO knowledge_chunks "
                    "(id, knowledge_base_id, document_id, knowledge_version_id, content, "
                    "contextualized_content, content_hash, created_at, updated_at) "
                    "VALUES (:id, :kb, :doc, :version, :content, :content, :hash, :now, :now)"
                ),
                {
                    "id": chunk_id,
                    "kb": kb_id,
                    "doc": doc_id,
                    "version": version_id,
                    "content": "ZK101 intersects F12 and J3l with Au anomaly",
                    "hash": suffix,
                    "now": now,
                },
            )
            retriever = LexicalRetriever(engine)
            assert retriever.refresh(chunk_ids=[chunk_id], connection=connection) == 1
            results = retriever.search(
                "ZK101",
                knowledge_base_ids=[kb_id],
                knowledge_version_id=version_id,
                connection=connection,
            )
            assert results
            assert results[0].chunk_id == chunk_id
            assert results[0].lexical_score >= 2
        finally:
            transaction.rollback()


def test_postgresql_fts_cjk_substring_fallback() -> None:
    engine = create_engine("postgresql+psycopg://postgres@localhost:5432/postgres")
    suffix = uuid4().hex[:8]
    kb_id = f"kb-fts-cjk-{suffix}"
    doc_id = f"doc-fts-cjk-{suffix}"
    version_id = f"ver-fts-cjk-{suffix}"
    chunk_id = f"chunk-fts-cjk-{suffix}"
    now = datetime.now(UTC)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(
                text(
                    "INSERT INTO knowledge_bases "
                    "(id, name, description, document_count, scope_type, status, "
                    "retrieval_config_json, chunk_config_json, pipeline_config_json, "
                    "created_at, updated_at) "
                    "VALUES (:id, 'CJK FTS test', '', 1, 'project', 'ready', '{}', '{}', '{}', "
                    ":now, :now)"
                ),
                {"id": kb_id, "now": now},
            )
            connection.execute(
                text(
                    "INSERT INTO knowledge_versions "
                    "(id, knowledge_base_id, version, status, created_at) "
                    "VALUES (:id, :kb, 'v1', 'published', :now)"
                ),
                {"id": version_id, "kb": kb_id, "now": now},
            )
            connection.execute(
                text(
                    "INSERT INTO knowledge_documents "
                    "(id, knowledge_base_id, file_id, file_name, file_type, file_hash, "
                    "created_at, updated_at) "
                    "VALUES (:id, :kb, :file, 'cjk.pdf', 'pdf', :hash, :now, :now)"
                ),
                {"id": doc_id, "kb": kb_id, "file": f"file-{suffix}", "hash": suffix, "now": now},
            )
            connection.execute(
                text(
                    "INSERT INTO knowledge_chunks "
                    "(id, knowledge_base_id, document_id, knowledge_version_id, content, "
                    "contextualized_content, content_hash, created_at, updated_at) "
                    "VALUES (:id, :kb, :doc, :version, :content, :content, :hash, :now, :now)"
                ),
                {
                    "id": chunk_id,
                    "kb": kb_id,
                    "doc": doc_id,
                    "version": version_id,
                    "content": "边坡工程地质：中风化变质岩，稳定性分析重点。",
                    "hash": suffix,
                    "now": now,
                },
            )
            retriever = LexicalRetriever(engine)
            assert retriever.refresh(chunk_ids=[chunk_id], connection=connection) == 1
            results = retriever.search(
                "边坡稳定性",
                knowledge_base_ids=[kb_id],
                knowledge_version_id=version_id,
                connection=connection,
            )
            assert results
            assert results[0].chunk_id == chunk_id
            assert results[0].lexical_score > 0
        finally:
            transaction.rollback()
