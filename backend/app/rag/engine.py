from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Engine, text

from app.core.config import Settings, get_settings
from app.db.session import build_engine
from app.rag.agent_team import KnowledgeRAGAgentTeam
from app.rag.answer import AnswerSynthesizer, GroundedAnswer
from app.rag.embedding.gateway import EmbeddingConfig, EmbeddingGateway
from app.rag.query import QueryAnalyzer
from app.rag.rerank.gateway import RerankConfig, RerankGateway
from app.rag.retrieval.fusion import RRFConfig, RRFFusion
from app.rag.retrieval.hybrid import HybridRetriever
from app.rag.retrieval.permissions import PermissionContext


class RagSearchRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    project_id: str | None = None
    query: str | None = Field(default=None, min_length=1)
    message: str | None = Field(default=None, min_length=1)
    knowledge_base_ids: list[str] = Field(default_factory=list)
    conversation_id: str | None = None
    task_id: str | None = None
    document_ids: list[str] = Field(default_factory=list)
    metadata_filters: dict[str, Any] = Field(default_factory=dict)
    top_k: int = Field(default=8, ge=1, le=50)
    answer: bool = True
    search_method: str | None = None
    reranking_enable: bool | None = None
    score_threshold_enabled: bool | None = None
    score_threshold: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def resolve_query(self) -> RagSearchRequest:
        if not self.query and self.message:
            self.query = self.message
        if not self.query:
            raise ValueError("query is required")
        return self


class RagSearchOutput(BaseModel):
    query: str
    answer: str
    evidences: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    retrieval_summary: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    no_evidence: bool = False
    answer_validation: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int


class KnowledgeRAGEngine:
    """The only public RAG execution boundary behind the rag.search tool."""

    def __init__(
        self,
        *,
        engine: Engine | None = None,
        embedding: EmbeddingGateway | None = None,
        reranker: RerankGateway | None = None,
        answer_synthesizer: AnswerSynthesizer | None = None,
        query_analyzer: QueryAnalyzer | None = None,
        fusion: RRFFusion | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.engine = engine or build_engine(self.settings.stage4_database_url)
        self.embedding = embedding or EmbeddingGateway(
            EmbeddingConfig.from_settings(self.settings)
        )
        self.reranker = reranker or RerankGateway(RerankConfig.from_settings(self.settings))
        self.answer_synthesizer = answer_synthesizer or AnswerSynthesizer()
        self.query_analyzer = query_analyzer or QueryAnalyzer()
        self.fusion = fusion or RRFFusion(RRFConfig(final_top_k=8))
        self.hybrid = HybridRetriever(self.engine, self.embedding)
        self.agent_team = KnowledgeRAGAgentTeam(self)

    async def search(
        self,
        request: RagSearchRequest,
        *,
        permission: PermissionContext | None = None,
    ) -> RagSearchOutput:
        if permission and permission.project_id:
            if request.project_id and request.project_id != permission.project_id:
                raise PermissionError("RAG project scope mismatch")
            if not request.project_id:
                request = request.model_copy(update={"project_id": permission.project_id})
        return await self.agent_team.search(request, permission=permission)

    @staticmethod
    def _make_output(
        *,
        request: RagSearchRequest,
        started_at: float,
        project_id: str,
        analyzed: Any,
        knowledge_base_count: int,
        vector_count: int,
        lexical_count: int,
        fusion_count: int,
        rerank_count: int,
        rerank_warnings: list[str],
        answer: GroundedAnswer,
        search_method: str,
        reranking_enabled: bool,
        score_threshold_enabled: bool,
    ) -> RagSearchOutput:
        del project_id
        return RagSearchOutput(
            query=request.query or "",
            answer=answer.answer,
            evidences=[item.model_dump(mode="json") for item in answer.evidences],
            citations=[item.model_dump(mode="json") for item in answer.citations],
            retrieval_summary={
                "analyzed": analyzed.model_dump(mode="json"),
                "knowledge_base_count": knowledge_base_count,
                "vector_count": vector_count,
                "lexical_count": lexical_count,
                "fusion_count": fusion_count,
                "rerank_count": rerank_count,
                "evidence_count": len(answer.evidences),
                "rerank_fallback": "rerank_unavailable" in rerank_warnings,
                "search_method": search_method,
                "reranking_enable": reranking_enabled,
                "score_threshold_enabled": score_threshold_enabled,
            },
            warnings=[*rerank_warnings, *answer.warnings],
            no_evidence=answer.no_evidence,
            answer_validation=answer.validation.model_dump(mode="json"),
            latency_ms=round((time.perf_counter() - started_at) * 1000),
        )

    def _retrieval_config(self, knowledge_base_ids: Sequence[str]) -> dict[str, Any]:
        if len(knowledge_base_ids) != 1:
            return {}
        with self.engine.connect() as connection:
            row = connection.execute(
                text("SELECT retrieval_config_json FROM knowledge_bases WHERE id = :id"),
                {"id": knowledge_base_ids[0]},
            ).first()
        return dict(row[0] or {}) if row else {}

    def _resolve_knowledge_bases(
        self,
        project_id: str,
        requested: Sequence[str],
        permission: PermissionContext,
    ) -> list[str]:
        requested_scope = list(requested) or permission.allowed_knowledge_bases
        requested_ids = (
            permission.filter_knowledge_bases(requested_scope) if requested_scope else None
        )
        query = text(
            "SELECT id FROM knowledge_bases WHERE project_id = :project_id "
            "AND status IN ('ready', 'published') "
            "AND (:requested_empty = true OR id = ANY(:requested_ids)) ORDER BY id"
        )
        params = {
            "project_id": project_id,
            "requested_empty": not requested_ids,
            "requested_ids": requested_ids or [],
        }
        with self.engine.connect() as connection:
            return [str(row[0]) for row in connection.execute(query, params).all()]

    def _load_chunks(self, chunk_ids: Sequence[str]) -> dict[str, dict[str, Any]]:
        if not chunk_ids:
            return {}
        query = text(
            "SELECT kc.id, kc.document_id, kb.id AS knowledge_base_id, "
            "kb.name AS knowledge_base_name, kd.title AS document_title, kd.page_count, "
            "kc.position AS chunk_position, kc.content, kc.heading_path, "
            "kc.page_start, kc.page_end, kc.token_count, "
            "kc.metadata_json, kc.content_hash, kc.parent_chunk_id "
            "FROM knowledge_chunks kc JOIN knowledge_documents kd ON kd.id = kc.document_id "
            "JOIN knowledge_bases kb ON kb.id = kc.knowledge_base_id "
            "WHERE kc.id = ANY(:chunk_ids)"
        )
        with self.engine.connect() as connection:
            rows = connection.execute(query, {"chunk_ids": list(chunk_ids)}).mappings().all()
        return {str(row["id"]): dict(row) for row in rows}

    @staticmethod
    def _empty(query: str, started: float, warnings: list[str]) -> RagSearchOutput:
        return RagSearchOutput(
            query=query,
            answer="当前知识库中没有找到足够证据支持该问题。",
            evidences=[],
            citations=[],
            retrieval_summary={"vector_count": 0, "lexical_count": 0, "evidence_count": 0},
            warnings=warnings + ["no_evidence"],
            no_evidence=True,
            answer_validation={"valid": True, "issues": []},
            latency_ms=round((time.perf_counter() - started) * 1000),
        )


rag_engine = KnowledgeRAGEngine()
