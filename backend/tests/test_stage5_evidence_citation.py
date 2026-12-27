from app.rag.evidence import (
    CitationBuilder,
    CitationValidator,
    EvidenceBuilder,
    EvidenceCandidate,
)


def test_evidence_and_citation_are_system_generated_and_traceable() -> None:
    evidences = EvidenceBuilder(final_top_k=2, evidence_token_budget=100).build(
        [
            EvidenceCandidate(
                chunk_id="chunk-1",
                document_id="doc-1",
                document_title="详查报告",
                content="Ⅰ号矿体受NE向断裂控制。",
                heading_path=["第四章 矿体地质", "4.2 构造"],
                page_start=42,
                page_end=42,
                retrieval_scores={"rrf_score": 0.4, "rerank_score": 0.9},
            ),
            EvidenceCandidate(
                chunk_id="chunk-2",
                document_id="doc-2",
                document_title="研究论文",
                content="硅化与黄铁矿化与矿化关系密切。",
                page_start=8,
                retrieval_scores={"rrf_score": 0.3, "rerank_score": 0.8},
            ),
        ]
    )
    citations = CitationBuilder().build(evidences)
    result = CitationValidator().validate(
        "主要受NE向断裂控制 [C1]，蚀变关系密切 [C2]。",
        evidences,
        citations,
        page_counts={"doc-1": 50, "doc-2": 10},
    )
    assert [evidence.evidence_id for evidence in evidences] == ["E1", "E2"]
    assert citations[0].document_id == "doc-1"
    assert result.valid


def test_citation_validator_rejects_unknown_or_unverifiable_citations() -> None:
    evidences = EvidenceBuilder().build(
        [
            EvidenceCandidate(
                chunk_id="chunk-1",
                document_id="doc-1",
                document_title="报告",
                content="source text",
                page_start=2,
            )
        ]
    )
    citations = CitationBuilder().build(evidences)
    result = CitationValidator().validate(
        "结论 [C99]。",
        evidences,
        citations,
        page_counts={"doc-1": 1},
    )
    assert not result.valid
    assert any("unknown citation" in error for error in result.errors)
