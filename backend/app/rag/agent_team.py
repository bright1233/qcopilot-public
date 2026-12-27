"""LangGraph team that runs the established hybrid RAG retrieval stages."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.rag.answer import GroundedAnswer
from app.rag.evidence import EvidenceBuilder, EvidenceCandidate
from app.rag.rerank.gateway import RerankCandidate
from app.rag.retrieval.fusion import ChunkIdentity
from app.rag.retrieval.permissions import PermissionContext

if TYPE_CHECKING:
    from app.rag.engine import KnowledgeRAGEngine, RagSearchOutput, RagSearchRequest


class RagTeamState(TypedDict, total=False):
    request: Any
    permission: PermissionContext | None
    started_at: float
    project_id: str | None
    query: str
    analyzed: Any
    knowledge_base_ids: list[str]
    permission_context: PermissionContext
    retrieval_config: dict[str, Any]
    search_method: str
    reranking_enabled: bool
    score_threshold_enabled: bool
    score_threshold: float
    hybrid_result: Any
    vector_results: list[Any]
    lexical_results: list[Any]
    fused: list[Any]
    rerank_results: list[Any]
    rerank_warnings: list[str]
    retrieval_warnings: list[str]
    evidences: list[Any]
    page_counts: dict[str, int]
    output: Any


class KnowledgeRAGAgentTeam:
    """Query, access, retrieval, ranking/evidence and grounded-answer agents."""

    def __init__(self, engine: KnowledgeRAGEngine) -> None:
        self.engine = engine
        self.graph = self._build_graph()

    async def search(
        self,
        request: RagSearchRequest,
        *,
        permission: PermissionContext | None = None,
    ) -> RagSearchOutput:
        state = await self.graph.ainvoke(
            {
                "request": request,
                "permission": permission,
                "started_at": time.perf_counter(),
                "query": request.query or "",
            },
            config={"recursion_limit": 12},
        )
        return state["output"]

    def _build_graph(self):
        engine = self.engine

        def query_understanding_agent(state: RagTeamState) -> dict[str, Any]:
            return {"analyzed": engine.query_analyzer.analyze(state["query"])}

        def knowledge_access_agent(state: RagTeamState) -> dict[str, Any]:
            request = state["request"]
            project_id = request.project_id or (
                state["permission"].project_id if state.get("permission") else None
            )
            if not project_id:
                return {
                    "output": engine._empty(
                        state["query"], state["started_at"], ["project_id_required"]
                    )
                }
            permission = state.get("permission") or PermissionContext(
                user_id="system", project_id=project_id
            )
            knowledge_base_ids = engine._resolve_knowledge_bases(
                project_id, request.knowledge_base_ids, permission
            )
            if not knowledge_base_ids:
                return {
                    "output": engine._empty(
                        state["query"], state["started_at"], ["knowledge_base_not_available"]
                    )
                }
            permission = permission.model_copy(
                update={"project_id": project_id, "allowed_knowledge_bases": knowledge_base_ids}
            )
            retrieval_config = engine._retrieval_config(knowledge_base_ids)
            search_method = str(
                request.search_method
                or retrieval_config.get("search_method")
                or retrieval_config.get("search_method_mode")
                or "hybrid_search"
            ).lower()
            reranking_enabled = (
                request.reranking_enable
                if request.reranking_enable is not None
                else bool(retrieval_config.get("reranking_enable", True))
            )
            score_threshold_enabled = (
                request.score_threshold_enabled
                if request.score_threshold_enabled is not None
                else bool(retrieval_config.get("score_threshold_enabled", False))
            )
            score_threshold = (
                request.score_threshold
                if request.score_threshold is not None
                else float(retrieval_config.get("score_threshold", 0.0) or 0.0)
            )
            return {
                "project_id": project_id,
                "knowledge_base_ids": knowledge_base_ids,
                "permission_context": permission,
                "retrieval_config": retrieval_config,
                "search_method": search_method,
                "reranking_enabled": reranking_enabled,
                "score_threshold_enabled": score_threshold_enabled,
                "score_threshold": score_threshold,
            }

        async def hybrid_retrieval_agent(state: RagTeamState) -> dict[str, Any]:
            request = state["request"]
            analyzed = state["analyzed"]
            hybrid_result = await engine.hybrid.search(
                analyzed.search_query,
                permission=state["permission_context"],
                knowledge_base_ids=state["knowledge_base_ids"],
                metadata_filters={**analyzed.metadata_filters, **request.metadata_filters},
                document_ids=request.document_ids or None,
                top_k=max(request.top_k, engine.fusion.config.rerank_top_k),
            )
            vector_results = hybrid_result.vector_results
            lexical_results = hybrid_result.lexical_results
            if state["search_method"] in {"full_text_search", "full_text", "keyword"}:
                vector_results = []
            elif state["search_method"] in {"semantic_search", "semantic", "vector"}:
                lexical_results = []
            return {
                "hybrid_result": hybrid_result,
                "vector_results": vector_results,
                "lexical_results": lexical_results,
                "retrieval_warnings": list(hybrid_result.warnings),
            }

        async def evidence_ranking_agent(state: RagTeamState) -> dict[str, Any]:
            request = state["request"]
            analyzed = state["analyzed"]
            hybrid_result = state["hybrid_result"]
            if analyzed.need_exact_term and not hybrid_result.lexical_results:
                return {
                    "output": engine._empty(
                        state["query"], state["started_at"], ["exact_identifier_not_found"]
                    )
                }
            vector_results = state["vector_results"]
            lexical_results = state["lexical_results"]
            candidate_ids = list(
                dict.fromkeys(
                    [item.chunk_id for item in vector_results]
                    + [item.chunk_id for item in lexical_results]
                )
            )
            rows = engine._load_chunks(candidate_ids)
            identities = {
                row["id"]: ChunkIdentity(
                    chunk_id=row["id"],
                    document_id=row["document_id"],
                    section_key=" > ".join(row["heading_path"] or []),
                    content_hash=row["content_hash"] or "",
                    parent_chunk_id=row["parent_chunk_id"],
                )
                for row in rows.values()
            }
            fused = engine.fusion.fuse(
                vector_results,
                lexical_results,
                identities=identities,
            )
            rerank_inputs = [
                RerankCandidate(
                    chunk_id=item.chunk_id,
                    text=rows[item.chunk_id]["content"],
                    heading_path=rows[item.chunk_id]["heading_path"] or [],
                    metadata=rows[item.chunk_id]["metadata_json"] or {},
                    base_score=item.rrf_score,
                )
                for item in fused
                if item.chunk_id in rows
            ]
            fallback_rerank = [
                item.model_copy(update={"rerank_score": item.rrf_score})
                for item in fused[: engine.reranker.config.candidate_limit]
            ]
            if state["reranking_enabled"]:
                rerank_results, rerank_warnings = await engine.reranker.rerank(
                    analyzed.search_query,
                    rerank_inputs,
                    fallback=fallback_rerank,
                )
            else:
                rerank_results, rerank_warnings = fallback_rerank, []
            rerank_rank = {
                item.chunk_id: item
                for item in rerank_results[: request.top_k]
                if not state["score_threshold_enabled"]
                or item.rerank_score >= state["score_threshold"]
            }
            rrf_scores = {item.chunk_id: item.rrf_score for item in fused}
            candidates = [
                EvidenceCandidate(
                    chunk_id=chunk_id,
                    document_id=rows[chunk_id]["document_id"],
                    document_title=rows[chunk_id]["document_title"],
                    content=rows[chunk_id]["content"],
                    heading_path=rows[chunk_id]["heading_path"] or [],
                    page_start=rows[chunk_id]["page_start"],
                    page_end=rows[chunk_id]["page_end"],
                    token_count=rows[chunk_id]["token_count"] or 0,
                    retrieval_scores={
                        "rrf_score": rrf_scores[chunk_id],
                        "rerank_score": rerank_rank[chunk_id].rerank_score,
                    },
                    metadata=rows[chunk_id]["metadata_json"] or {},
                    content_hash=rows[chunk_id]["content_hash"] or "",
                    knowledge_base_id=rows[chunk_id]["knowledge_base_id"],
                    knowledge_base_name=rows[chunk_id]["knowledge_base_name"],
                    chunk_position=rows[chunk_id]["chunk_position"],
                )
                for chunk_id in rerank_rank
                if chunk_id in rows and chunk_id in rrf_scores
            ]
            return {
                "fused": fused,
                "rerank_results": rerank_results,
                "rerank_warnings": [
                    *state.get("retrieval_warnings", []),
                    *rerank_warnings,
                ],
                "evidences": EvidenceBuilder(final_top_k=request.top_k).build(candidates),
                "page_counts": {row["document_id"]: row["page_count"] for row in rows.values()},
            }

        async def grounded_answer_agent(state: RagTeamState) -> dict[str, Any]:
            request = state["request"]
            evidences = state.get("evidences", [])
            answer = (
                await engine.answer_synthesizer.synthesize(
                    state["query"], evidences, page_counts=state.get("page_counts", {})
                )
                if request.answer
                else GroundedAnswer(
                    query=state["query"],
                    answer="",
                    evidences=evidences,
                    citations=[],
                    validation={"valid": True},
                )
            )
            return {
                "output": engine._make_output(
                    request=request,
                    started_at=state["started_at"],
                    project_id=state["project_id"],
                    analyzed=state["analyzed"],
                    knowledge_base_count=len(state["knowledge_base_ids"]),
                    vector_count=len(state["hybrid_result"].vector_results),
                    lexical_count=len(state["hybrid_result"].lexical_results),
                    fusion_count=len(state.get("fused", [])),
                    rerank_count=len(state.get("rerank_results", [])),
                    rerank_warnings=state.get("rerank_warnings", []),
                    answer=answer,
                    search_method=state["search_method"],
                    reranking_enabled=state["reranking_enabled"],
                    score_threshold_enabled=state["score_threshold_enabled"],
                )
            }

        graph = StateGraph(RagTeamState)
        graph.add_node("query_understanding_agent", query_understanding_agent)
        graph.add_node("knowledge_access_agent", knowledge_access_agent)
        graph.add_node("hybrid_retrieval_agent", hybrid_retrieval_agent)
        graph.add_node("evidence_ranking_agent", evidence_ranking_agent)
        graph.add_node("grounded_answer_agent", grounded_answer_agent)
        graph.add_edge(START, "query_understanding_agent")
        graph.add_edge("query_understanding_agent", "knowledge_access_agent")
        graph.add_conditional_edges(
            "knowledge_access_agent",
            lambda state: "finish" if state.get("output") else "retrieve",
            {"finish": END, "retrieve": "hybrid_retrieval_agent"},
        )
        graph.add_edge("hybrid_retrieval_agent", "evidence_ranking_agent")
        graph.add_conditional_edges(
            "evidence_ranking_agent",
            lambda state: "finish" if state.get("output") else "answer",
            {"finish": END, "answer": "grounded_answer_agent"},
        )
        graph.add_edge("grounded_answer_agent", END)
        return graph.compile()


__all__ = ["KnowledgeRAGAgentTeam", "RagTeamState"]
