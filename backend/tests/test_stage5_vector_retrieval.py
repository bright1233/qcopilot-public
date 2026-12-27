import asyncio
import threading
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from app.rag.embedding.gateway import (
    EmbeddingConfig,
    EmbeddingGateway,
    EmbeddingUnavailableError,
)
from app.rag.retrieval.hybrid import HybridRetriever
from app.rag.retrieval.lexical import LexicalCandidate
from app.rag.retrieval.permissions import PermissionContext
from app.rag.retrieval.vector import VectorCandidate


@pytest.mark.asyncio
async def test_hybrid_retrieval_applies_permission_before_vector_or_lexical_search() -> None:
    engine = create_engine("postgresql+psycopg://postgres@localhost:5432/postgres")
    gateway = EmbeddingGateway(
        EmbeddingConfig(provider="mock", model="mock-v1", dimension=128, version="v1")
    )
    suffix = uuid4().hex[:8]
    kb_id = f"kb-vector-{suffix}"
    doc_id = f"doc-vector-{suffix}"
    version_id = f"ver-vector-{suffix}"
    chunk_id = f"chunk-vector-{suffix}"
    now = datetime.now(UTC)
    vector = await gateway.embed_query("ZK101 Au")
    vector_literal = "[" + ",".join(str(value) for value in vector) + "]"
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(
                text(
                    "INSERT INTO knowledge_bases "
                    "(id, name, description, document_count, scope_type, project_id, status, "
                    "published_version, retrieval_config_json, chunk_config_json, "
                    "pipeline_config_json, "
                    "created_at, updated_at) "
                    "VALUES (:id, 'Vector test', '', 1, 'project', 'project_001', 'ready', 'v1', "
                    "'{}', '{}', '{}', :now, :now)"
                ),
                {"id": kb_id, "now": now},
            )
            connection.execute(
                text(
                    "INSERT INTO knowledge_versions "
                    "(id, knowledge_base_id, version, status, embedding_version, created_at) "
                    "VALUES (:id, :kb, 'v1', 'published', 'v1', :now)"
                ),
                {"id": version_id, "kb": kb_id, "now": now},
            )
            connection.execute(
                text(
                    "INSERT INTO knowledge_documents "
                    "(id, knowledge_base_id, project_id, file_id, file_name, file_type, file_hash, "
                    "created_at, updated_at) VALUES (:id, :kb, 'project_001', :file, 'vector.pdf', "
                    "'pdf', :hash, :now, :now)"
                ),
                {"id": doc_id, "kb": kb_id, "file": f"file-{suffix}", "hash": suffix, "now": now},
            )
            connection.execute(
                text(
                    "INSERT INTO knowledge_chunks "
                    "(id, knowledge_base_id, document_id, knowledge_version_id, content, "
                    "contextualized_content, metadata_json, embedding, embedding_version, "
                    "fts_status, content_hash, created_at, updated_at) "
                    "VALUES (:id, :kb, :doc, :version, :content, :content, :metadata, "
                    "CAST(:embedding AS vector), 'v1', 'pending', :hash, :now, :now)"
                ),
                {
                    "id": chunk_id,
                    "kb": kb_id,
                    "doc": doc_id,
                    "version": version_id,
                    "content": "ZK101 Au anomaly",
                    "metadata": '{"project_id":"project_001","mineral":["Au"]}',
                    "embedding": vector_literal,
                    "hash": suffix,
                    "now": now,
                },
            )
            retriever = HybridRetriever(engine, gateway)
            # Lexical retrieval is intentionally limited to chunks whose FTS
            # index has been refreshed.  The fixture inserts a pending chunk
            # to exercise vector retrieval, so publish its lexical index
            # before asserting the hybrid result.
            retriever.lexical.refresh(chunk_ids=[chunk_id], connection=connection)
            allowed = PermissionContext(
                user_id="user-1",
                project_id="project_001",
                allowed_knowledge_bases=[kb_id],
            )
            result = await retriever.search(
                "ZK101",
                permission=allowed,
                knowledge_base_ids=[kb_id],
                knowledge_version_id=version_id,
                connection=connection,
            )
            assert result.vector_results[0].chunk_id == chunk_id
            assert result.lexical_results[0].chunk_id == chunk_id

            denied = PermissionContext(
                user_id="user-2",
                project_id="project_001",
                allowed_knowledge_bases=[],
            )
            denied_result = await retriever.search(
                "ZK101",
                permission=denied,
                knowledge_base_ids=[kb_id],
                knowledge_version_id=version_id,
                connection=connection,
            )
            assert denied_result.vector_results == []
            assert denied_result.lexical_results == []
        finally:
            transaction.rollback()


@pytest.mark.asyncio
async def test_hybrid_retrieval_overlaps_embedding_and_lexical_without_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The engine-backed path overlaps independent remote/FTS work safely."""

    lexical_started = threading.Event()

    class FakeEmbedding:
        config = SimpleNamespace(dimension=1, storage_column="embedding")
        space = SimpleNamespace(version="v1")

        async def embed_query(self, query: str) -> list[float]:
            del query
            assert await asyncio.to_thread(lexical_started.wait, 1.0)
            return [0.25]

    retriever = HybridRetriever(object(), FakeEmbedding())

    def lexical_search(*args, **kwargs):
        del args, kwargs
        lexical_started.set()
        return [LexicalCandidate(chunk_id="lexical", lexical_score=1.0, rank=1)]

    def vector_search(*args, **kwargs):
        del args, kwargs
        return [VectorCandidate(chunk_id="vector", vector_score=0.9, rank=1)]

    monkeypatch.setattr(retriever.lexical, "search", lexical_search)
    monkeypatch.setattr(retriever.vector, "search", vector_search)
    result = await retriever.search(
        "边坡稳定性",
        permission=PermissionContext(
            user_id="u1",
            project_id="project_001",
            allowed_knowledge_bases=["kb1"],
        ),
        knowledge_base_ids=["kb1"],
    )

    assert [item.chunk_id for item in result.vector_results] == ["vector"]
    assert [item.chunk_id for item in result.lexical_results] == ["lexical"]


@pytest.mark.asyncio
async def test_hybrid_retrieval_keeps_lexical_results_when_embedding_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailingEmbedding:
        config = SimpleNamespace(dimension=1, storage_column="embedding")
        space = SimpleNamespace(version="v1")

        async def embed_query(self, query: str) -> list[float]:
            del query
            raise EmbeddingUnavailableError("provider unavailable")

    retriever = HybridRetriever(object(), FailingEmbedding())
    monkeypatch.setattr(
        retriever.lexical,
        "search",
        lambda *args, **kwargs: [LexicalCandidate(chunk_id="lexical", lexical_score=1.0, rank=1)],
    )
    vector_called = False

    def vector_search(*args, **kwargs):
        nonlocal vector_called
        vector_called = True
        return []

    monkeypatch.setattr(retriever.vector, "search", vector_search)
    result = await retriever.search(
        "边坡稳定性",
        permission=PermissionContext(
            user_id="u1",
            project_id="project_001",
            allowed_knowledge_bases=["kb1"],
        ),
        knowledge_base_ids=["kb1"],
    )

    assert result.vector_results == []
    assert [item.chunk_id for item in result.lexical_results] == ["lexical"]
    assert result.warnings == ["embedding_unavailable", "vector_retrieval_skipped"]
    assert vector_called is False
