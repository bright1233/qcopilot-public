from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import Engine, inspect, text


class LexicalCandidate(BaseModel):
    chunk_id: str
    lexical_score: float
    rank: int = Field(ge=1)


class LexicalRetriever:
    """PostgreSQL FTS retriever with a narrow exact-identifier channel."""

    _EXACT_TERM = re.compile(r"\b(?:ZK[\w-]+|\d{2}[A-Z]\d{2}-\d{2}|F\d+|[JKTQP]\d+[a-z]?)\b")
    _ASCII_TERM = re.compile(r"\b[A-Za-z][A-Za-z0-9_./-]{1,31}\b")
    _CJK_RUN = re.compile(r"[\u3400-\u9fff]+")

    @classmethod
    def _cjk_terms(cls, query: str) -> list[str]:
        """Return bounded CJK n-grams for PostgreSQL's non-segmenting FTS.

        The ``simple`` PostgreSQL dictionary treats a continuous Chinese
        sentence as one token.  A query such as ``边坡稳定性`` therefore cannot
        match a chunk containing ``边坡`` and ``稳定性`` unless we provide a
        small, parameterised substring channel.  Keep this fallback bounded
        and deterministic; ASCII identifiers continue to use the exact
        channel above.
        """

        terms: list[str] = []
        seen: set[str] = set()
        for run in cls._CJK_RUN.findall(query):
            candidates = [run]
            for size in (3, 2):
                candidates.extend(run[index : index + size] for index in range(len(run) - size + 1))
            for term in candidates:
                if len(term) < 2 or term in seen:
                    continue
                seen.add(term)
                terms.append(term)
                if len(terms) >= 16:
                    return terms
        return terms

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def refresh(self, *, chunk_ids: Sequence[str] | None = None, connection: Any = None) -> int:
        statement = text(
            "UPDATE knowledge_chunks "
            "SET fts_document = to_tsvector('simple', coalesce(contextualized_content, content)), "
            "fts_status = 'ready' "
            "WHERE (:has_filter = false OR id = ANY(:chunk_ids))"
        )
        params = {
            "has_filter": bool(chunk_ids),
            "chunk_ids": list(chunk_ids or []),
        }
        if connection is not None:
            return int(connection.execute(statement, params).rowcount or 0)
        with self.engine.begin() as conn:
            return int(conn.execute(statement, params).rowcount or 0)

    def search(
        self,
        query: str,
        *,
        knowledge_base_ids: Sequence[str],
        top_k: int = 10,
        project_id: str | None = None,
        knowledge_version_id: str | None = None,
        allowed_document_ids: Sequence[str] | None = None,
        connection: Any = None,
    ) -> list[LexicalCandidate]:
        if not query.strip() or not knowledge_base_ids:
            return []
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
        exact_term = self._EXACT_TERM.search(query)
        lexical_term = next(
            (term for term in self._ASCII_TERM.findall(query) if term.upper() != "AND"),
            "",
        )
        cjk_terms = self._cjk_terms(query)
        cjk_matches = [
            f"coalesce(kc.contextualized_content, kc.content) ILIKE '%' || :cjk_term_{index} || '%'"
            for index, _ in enumerate(cjk_terms)
        ]
        cjk_match_sql = " OR ".join(cjk_matches) or "FALSE"
        cjk_score_sql = (
            " + ".join(
                f"CASE WHEN {condition} THEN {1.5 if len(term) >= 3 else 0.75} ELSE 0.0 END"
                for condition, term in zip(cjk_matches, cjk_terms, strict=False)
            )
            or "0.0"
        )
        statement = text(
            "SELECT kc.id, "
            "ts_rank_cd(coalesce(kc.fts_document, ''::tsvector), "
            "websearch_to_tsquery('simple', :query)) "
            "+ CASE WHEN :exact_term <> '' AND kc.content ILIKE '%' || :exact_term || '%' "
            "THEN 2.0 ELSE 0.0 END "
            "+ CASE WHEN :lexical_term <> '' AND kc.content ILIKE '%' || :lexical_term || '%' "
            "THEN 1.0 ELSE 0.0 END + " + cjk_score_sql + " AS score "
            "FROM knowledge_chunks kc "
            "JOIN knowledge_documents kd ON kd.id = kc.document_id "
            "JOIN knowledge_bases kb ON kb.id = kc.knowledge_base_id "
            "JOIN knowledge_versions kv ON kv.id = kc.knowledge_version_id "
            "WHERE kc.knowledge_base_id = ANY(:knowledge_base_ids) "
            + " ".join(lifecycle_filters)
            + " "
            "AND kv.status = 'published' "
            "AND (kb.published_version IS NULL OR kv.version = kb.published_version) "
            "AND kc.fts_status = 'ready' "
            "AND (CAST(:project_id AS TEXT) IS NULL "
            "OR kc.metadata_json ->> 'project_id' = :project_id) "
            "AND (CAST(:version_id AS TEXT) IS NULL OR kc.knowledge_version_id = :version_id) "
            "AND (:documents_empty = true OR kc.document_id = ANY(:document_ids)) "
            "AND (kc.fts_document @@ websearch_to_tsquery('simple', :query) "
            "OR (:exact_term <> '' AND kc.content ILIKE '%' || :exact_term || '%' ) "
            "OR (:lexical_term <> '' AND kc.content ILIKE '%' || :lexical_term || '%') "
            "OR (" + cjk_match_sql + ")) "
            "ORDER BY score DESC, id "
            "LIMIT :top_k"
        )
        params = {
            "query": query,
            "exact_term": exact_term.group(0) if exact_term else "",
            "lexical_term": lexical_term,
            "knowledge_base_ids": list(knowledge_base_ids),
            "project_id": project_id,
            "version_id": knowledge_version_id,
            "documents_empty": not allowed_document_ids,
            "document_ids": list(allowed_document_ids or []),
            "top_k": min(max(top_k, 1), 100),
        }
        params.update({f"cjk_term_{index}": term for index, term in enumerate(cjk_terms)})
        if connection is not None:
            rows = connection.execute(statement, params).mappings().all()
        else:
            with self.engine.connect() as conn:
                rows = conn.execute(statement, params).mappings().all()
        return [
            LexicalCandidate(chunk_id=str(row["id"]), lexical_score=float(row["score"]), rank=index)
            for index, row in enumerate(rows, start=1)
        ]
