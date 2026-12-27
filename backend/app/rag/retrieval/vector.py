from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import Engine, inspect, text

from app.rag.retrieval.permissions import PermissionContext

_EMBEDDING_COLUMNS = {"embedding": "embedding", "embedding_v2": "embedding_v2"}


class VectorCandidate(BaseModel):
    chunk_id: str
    vector_score: float
    rank: int = Field(ge=1)


class VectorRetriever:
    def __init__(
        self,
        engine: Engine,
        *,
        dimension: int = 128,
        embedding_column: str = "embedding",
    ) -> None:
        self.engine = engine
        self.dimension = dimension
        if embedding_column not in _EMBEDDING_COLUMNS:
            raise ValueError(f"unsupported embedding storage column: {embedding_column}")
        self.embedding_column = embedding_column

    def search(
        self,
        query_vector: Sequence[float],
        *,
        permission: PermissionContext,
        knowledge_base_ids: Sequence[str] | None = None,
        knowledge_version_id: str | None = None,
        embedding_version: str | None = None,
        metadata_filters: dict[str, Any] | None = None,
        document_ids: Sequence[str] | None = None,
        top_k: int = 10,
        connection: Any = None,
    ) -> list[VectorCandidate]:
        if len(query_vector) != self.dimension:
            raise ValueError(
                f"query vector dimension {len(query_vector)} != configured {self.dimension}"
            )
        lifecycle_filters = [
            "AND kd.status != 'disabled'",
            "AND NOT (kc.chunk_type = 'figure_caption_chunk' AND "
            "(trim(coalesce(kc.content, '')) = '' OR "
            "trim(kc.content) = trim(coalesce(kc.metadata_json ->> 'figure_ref', ''))))",
        ]
        inspector = inspect(connection or self.engine)
        chunk_columns = {item["name"] for item in inspector.get_columns("knowledge_chunks")}
        document_columns = {item["name"] for item in inspector.get_columns("knowledge_documents")}
        if "enabled" in chunk_columns:
            lifecycle_filters.append("AND kc.enabled = true")
        if "enabled" in document_columns:
            lifecycle_filters.append("AND kd.enabled = true")
        if "archived" in document_columns:
            lifecycle_filters.append("AND kd.archived = false")
        allowed_kbs = permission.filter_knowledge_bases(knowledge_base_ids)
        allowed_documents = permission.filter_documents(document_ids)
        if not allowed_kbs or allowed_documents == []:
            return []
        column = _EMBEDDING_COLUMNS[self.embedding_column]
        statement = text(
            f"SELECT kc.id, 1 - (kc.{column} <=> CAST(:query_vector AS vector)) AS score "
            "FROM knowledge_chunks kc "
            "JOIN knowledge_bases kb ON kb.id = kc.knowledge_base_id "
            "JOIN knowledge_documents kd ON kd.id = kc.document_id "
            "JOIN knowledge_versions kv ON kv.id = kc.knowledge_version_id "
            f"WHERE kc.{column} IS NOT NULL "
            + " ".join(lifecycle_filters)
            + " "
            "AND kc.knowledge_base_id = ANY(:knowledge_base_ids) "
            "AND kv.status = 'published' "
            "AND (kb.published_version IS NULL OR kv.version = kb.published_version) "
            "AND (CAST(:project_id AS TEXT) IS NULL OR kb.project_id = :project_id) "
            "AND (CAST(:version_id AS TEXT) IS NULL OR kc.knowledge_version_id = :version_id) "
            "AND (CAST(:embedding_version AS TEXT) IS NULL "
            "OR kc.embedding_version = :embedding_version) "
            "AND CAST(kc.metadata_json AS JSONB) @> CAST(:metadata_filter AS JSONB) "
            "AND (:documents_empty = true OR kc.document_id = ANY(:document_ids)) "
            f"ORDER BY kc.{column} <=> CAST(:query_vector AS vector), kc.id "
            "LIMIT :top_k"
        )
        params = {
            "query_vector": "[" + ",".join(str(float(value)) for value in query_vector) + "]",
            "knowledge_base_ids": allowed_kbs,
            "project_id": permission.project_id,
            "version_id": knowledge_version_id,
            "embedding_version": embedding_version,
            "metadata_filter": json.dumps(metadata_filters or {}, ensure_ascii=False),
            "documents_empty": not allowed_documents,
            "document_ids": list(allowed_documents or []),
            "top_k": min(max(top_k, 1), 100),
        }
        if connection is not None:
            rows = connection.execute(statement, params).mappings().all()
        else:
            with self.engine.connect() as conn:
                rows = conn.execute(statement, params).mappings().all()
        return [
            VectorCandidate(chunk_id=str(row["id"]), vector_score=float(row["score"]), rank=index)
            for index, row in enumerate(rows, start=1)
        ]
