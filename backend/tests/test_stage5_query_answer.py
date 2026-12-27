import pytest

from app.rag.answer import NO_EVIDENCE_TEXT, AnswerSynthesizer
from app.rag.evidence import Evidence
from app.rag.query import QueryAnalyzer


def test_query_analyzer_keeps_original_query_and_marks_exact_term() -> None:
    query = "报告中 ZK101 的 Au 异常受什么断裂控制？"
    analyzed = QueryAnalyzer().analyze(query)
    assert analyzed.search_query == query
    assert analyzed.need_exact_term
    assert "ZK101" in analyzed.keywords
    assert analyzed.expanded_queries


@pytest.mark.asyncio
async def test_answer_synthesizer_returns_no_evidence_without_inventing() -> None:
    result = await AnswerSynthesizer().synthesize("2028 年新增储量", [])
    assert result.no_evidence
    assert result.answer == NO_EVIDENCE_TEXT
    assert result.citations == []


@pytest.mark.asyncio
async def test_answer_synthesizer_repairs_invalid_llm_citation() -> None:
    evidence = Evidence(
        evidence_id="E1",
        chunk_id="chunk-1",
        document_id="doc-1",
        document_title="报告",
        content="ZK101 揭露黄铁矿化。",
        page_start=5,
        retrieval_scores={"rrf_score": 0.2},
    )

    async def bad_generator(query, evidences, citations):
        return "结论 [C99]"

    result = await AnswerSynthesizer(generator=bad_generator).synthesize("ZK101", [evidence])
    assert result.validation.valid
    assert "C1" in result.answer
    assert "citation_repaired" in result.warnings
