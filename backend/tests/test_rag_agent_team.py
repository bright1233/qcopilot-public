import pytest

from app.rag.agent_team import KnowledgeRAGAgentTeam
from app.rag.answer import GroundedAnswer
from app.rag.engine import KnowledgeRAGEngine, RagSearchRequest
from app.rag.evidence import CitationBuilder, CitationValidationResult
from app.rag.query import QueryAnalyzer
from app.rag.rerank.gateway import RerankConfig, RerankResult
from app.rag.retrieval.fusion import RRFFusion
from app.rag.retrieval.hybrid import HybridRetrievalResult
from app.rag.retrieval.lexical import LexicalCandidate
from app.rag.retrieval.permissions import PermissionContext
from app.rag.retrieval.vector import VectorCandidate


class _EmptyRouteEngine:
    query_analyzer = QueryAnalyzer()
    _empty = staticmethod(KnowledgeRAGEngine._empty)


@pytest.mark.asyncio
async def test_rag_agent_team_routes_missing_project_without_retrieval() -> None:
    team = KnowledgeRAGAgentTeam(_EmptyRouteEngine())
    result = await team.search(RagSearchRequest(query="找矿预测依据"))

    assert result.no_evidence
    assert "project_id_required" in result.warnings
    assert result.retrieval_summary["evidence_count"] == 0


@pytest.mark.asyncio
async def test_rag_engine_rejects_permission_project_scope_mismatch() -> None:
    engine = KnowledgeRAGEngine.__new__(KnowledgeRAGEngine)

    with pytest.raises(PermissionError, match="project scope"):
        await engine.search(
            RagSearchRequest(project_id="project_b", query="跨项目检索"),
            permission=PermissionContext(user_id="user_a", project_id="project_a"),
        )


def test_rag_agent_team_graph_exposes_bounded_domain_stages() -> None:
    team = KnowledgeRAGAgentTeam(_EmptyRouteEngine())
    node_names = set(team.graph.get_graph().nodes)

    assert {
        "query_understanding_agent",
        "knowledge_access_agent",
        "hybrid_retrieval_agent",
        "evidence_ranking_agent",
        "grounded_answer_agent",
    }.issubset(node_names)


class _Hybrid:
    async def search(self, query, **kwargs):
        assert query == "query"
        return HybridRetrievalResult(
            query=query,
            vector_results=[VectorCandidate(chunk_id="chunk-1", vector_score=0.9, rank=1)],
            lexical_results=[LexicalCandidate(chunk_id="chunk-1", lexical_score=0.8, rank=1)],
            allowed_knowledge_base_ids=kwargs["knowledge_base_ids"],
        )


class _Reranker:
    config = RerankConfig(candidate_limit=10, top_n=8)

    async def rerank(self, query, candidates, *, fallback):
        return [RerankResult(chunk_id="chunk-1", rerank_score=0.9, rank=1)], []


class _AnswerSynthesizer:
    async def synthesize(self, query, evidences, *, page_counts):
        del page_counts
        citations = CitationBuilder().build(evidences)
        return GroundedAnswer(
            query=query,
            answer="依据项目资料给出回答 [C1]。",
            evidences=list(evidences),
            citations=citations,
            validation=CitationValidationResult(valid=True, cited_ids=["C1"]),
            citation_count=len(citations),
        )


class _CompleteRouteEngine(_EmptyRouteEngine):
    fusion = RRFFusion()
    hybrid = _Hybrid()
    reranker = _Reranker()
    answer_synthesizer = _AnswerSynthesizer()
    _retrieval_config = staticmethod(lambda *_: {})
    _resolve_knowledge_bases = staticmethod(lambda *_: ["kb-1"])
    _make_output = staticmethod(KnowledgeRAGEngine._make_output)

    @staticmethod
    def _load_chunks(chunk_ids):
        assert chunk_ids == ["chunk-1"]
        return {
            "chunk-1": {
                "id": "chunk-1",
                "document_id": "doc-1",
                "document_title": "地质报告",
                "page_count": 4,
                "chunk_position": 1,
                "content": "项目证据正文。",
                "heading_path": ["地质特征"],
                "page_start": 1,
                "page_end": 1,
                "token_count": 10,
                "metadata_json": {},
                "content_hash": "hash-1",
                "parent_chunk_id": None,
                "knowledge_base_id": "kb-1",
                "knowledge_base_name": "项目知识库",
            }
        }


@pytest.mark.asyncio
async def test_rag_agent_team_runs_retrieval_fusion_and_grounded_answer() -> None:
    team = KnowledgeRAGAgentTeam(_CompleteRouteEngine())
    result = await team.search(
        RagSearchRequest(project_id="project-1", query="query", answer=True)
    )

    assert result.answer == "依据项目资料给出回答 [C1]。"
    assert result.citations[0]["citation_id"] == "C1"
    assert result.retrieval_summary["fusion_count"] == 1
    assert result.retrieval_summary["evidence_count"] == 1
