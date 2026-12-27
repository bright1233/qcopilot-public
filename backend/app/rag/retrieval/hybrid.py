from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import Engine

from app.rag.embedding.gateway import EmbeddingGateway, EmbeddingUnavailableError
from app.rag.retrieval.lexical import LexicalCandidate, LexicalRetriever
from app.rag.retrieval.permissions import PermissionContext
from app.rag.retrieval.vector import VectorCandidate, VectorRetriever


class HybridRetrievalResult(BaseModel):
    query: str
    vector_results: list[VectorCandidate] = Field(default_factory=list)
    lexical_results: list[LexicalCandidate] = Field(default_factory=list)
    allowed_knowledge_base_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class HybridRetriever:
    def __init__(self, engine: Engine, embedding: EmbeddingGateway) -> None:
        self.embedding = embedding
        self.vector = VectorRetriever(
            engine,
            dimension=embedding.config.dimension,
            embedding_column=embedding.config.storage_column,
        )
        self.lexical = LexicalRetriever(engine)

    async def search(
        self,
        query: str,
        *,
        permission: PermissionContext,
        knowledge_base_ids: Sequence[str] | None = None,
        knowledge_version_id: str | None = None,
        metadata_filters: dict[str, Any] | None = None,
        document_ids: Sequence[str] | None = None,
        top_k: int = 10,
        connection: Any = None,
    ) -> HybridRetrievalResult:
        allowed_kbs = permission.filter_knowledge_bases(knowledge_base_ids)
        allowed_documents = permission.filter_documents(document_ids)
        if not allowed_kbs or allowed_documents == []:
            return HybridRetrievalResult(query=query, allowed_knowledge_base_ids=allowed_kbs)
        # A caller-provided connection belongs to its transaction and cannot
        # safely be used by two worker threads.  Keep that path deterministic;
        # the normal engine-backed path can overlap the remote embedding call
        # with PostgreSQL FTS, then run vector search once the embedding is
        # available.  This reduces the common latency from
        # ``embedding + lexical + vector`` to ``max(embedding, lexical) + vector``
        # without changing candidate ordering or permission filters.
        if connection is not None:
            retrieval_warnings: list[str] = []
            try:
                query_vector = await self.embedding.embed_query(query)
            except EmbeddingUnavailableError:
                query_vector = None
                retrieval_warnings = ["embedding_unavailable", "vector_retrieval_skipped"]
            vector_results = (
                self.vector.search(
                    query_vector,
                    permission=permission,
                    knowledge_base_ids=allowed_kbs,
                    knowledge_version_id=knowledge_version_id,
                    embedding_version=self.embedding.space.version,
                    metadata_filters=metadata_filters,
                    document_ids=allowed_documents,
                    top_k=top_k,
                    connection=connection,
                )
                if query_vector is not None
                else []
            )
            lexical_results = self.lexical.search(
                query,
                knowledge_base_ids=allowed_kbs,
                top_k=top_k,
                project_id=permission.project_id,
                knowledge_version_id=knowledge_version_id,
                allowed_document_ids=allowed_documents,
                connection=connection,
            )
        else:
            embedding_result, lexical_result = await asyncio.gather(
                self.embedding.embed_query(query),
                asyncio.to_thread(
                    self.lexical.search,
                    query,
                    knowledge_base_ids=allowed_kbs,
                    top_k=top_k,
                    project_id=permission.project_id,
                    knowledge_version_id=knowledge_version_id,
                    allowed_document_ids=allowed_documents,
                    connection=None,
                ),
                return_exceptions=True,
            )
            if isinstance(embedding_result, EmbeddingUnavailableError):
                query_vector = None
                retrieval_warnings = ["embedding_unavailable", "vector_retrieval_skipped"]
            elif isinstance(embedding_result, BaseException):
                raise embedding_result
            else:
                query_vector = embedding_result
                retrieval_warnings = []
            if isinstance(lexical_result, BaseException):
                raise lexical_result
            lexical_results = lexical_result
            vector_results = (
                await asyncio.to_thread(
                    self.vector.search,
                    query_vector,
                    permission=permission,
                    knowledge_base_ids=allowed_kbs,
                    knowledge_version_id=knowledge_version_id,
                    embedding_version=self.embedding.space.version,
                    metadata_filters=metadata_filters,
                    document_ids=allowed_documents,
                    top_k=top_k,
                    connection=None,
                )
                if query_vector is not None
                else []
            )
        return HybridRetrievalResult(
            query=query,
            vector_results=vector_results,
            lexical_results=lexical_results,
            allowed_knowledge_base_ids=allowed_kbs,
            warnings=retrieval_warnings,
        )
