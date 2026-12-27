from __future__ import annotations

from app.reporting.claims import ClaimExtractor, NumericFactValidator
from app.reporting.domain import ReportFact, SourceRef
from app.reporting.registries import FactRegistry
from app.reporting.section_generator import ContentBlock, ReportContentIR


def _fact(key: str, value, unit: str | None, source_type: str, source_id: str) -> ReportFact:
    return ReportFact(
        report_version_id="version-1",
        section_id="section-1",
        fact_key=key,
        value=value,
        unit=unit,
        value_type="number",
        source_type=source_type,
        source_ref=SourceRef(source_type=source_type, source_id=source_id),
    )


def test_claim_extractor_classifies_numeric_document_and_recommendation_claims() -> None:
    data_ref = SourceRef(source_type="data_query", source_id="result-1")
    rag_ref = SourceRef(source_type="rag_evidence", source_id="C-1")
    content = ReportContentIR(
        section_key="overview",
        title="项目概况",
        blocks=[
            ContentBlock(
                block_type="paragraph",
                text="项目面积为2.35 km²。",
                source_refs=[data_ref],
            ),
            ContentBlock(
                block_type="quote",
                text="资料记载边坡为岩质边坡[C-1]。",
                source_refs=[rag_ref],
            ),
            ContentBlock(
                block_type="paragraph",
                text="建议增加监测频次。",
                source_refs=[rag_ref],
            ),
            ContentBlock(
                block_type="paragraph",
                text="结构化查询结果：result-17",
                source_refs=[data_ref],
            ),
        ],
    )

    result = ClaimExtractor().extract(
        content,
        report_version_id="version-1",
        section_id="section-1",
    )

    assert result.numeric_claim_count == 1
    assert [claim.claim_type for claim in result.claims] == [
        "numeric",
        "document_fact",
        "recommendation",
        "categorical",
    ]
    assert result.unsupported_numeric_claim_count == 0


def test_numeric_validator_requires_a_matching_source_backed_fact() -> None:
    source = SourceRef(source_type="data_query", source_id="result-1")
    content = ReportContentIR(
        section_key="overview",
        title="项目概况",
        blocks=[
            ContentBlock(
                block_type="paragraph",
                text="项目面积为2.35 km²。",
                source_refs=[source],
            ),
            ContentBlock(
                block_type="paragraph",
                text="断层数量为15条。",
                source_refs=[source],
            ),
            ContentBlock(block_type="paragraph", text="高程为800 m。"),
        ],
    )
    extraction = ClaimExtractor().extract(
        content,
        report_version_id="version-1",
        section_id="section-1",
    )
    facts = FactRegistry()
    facts.register(_fact("project_area", 2.35, "km²", "data_query", "result-1"))

    validation = NumericFactValidator().validate(extraction.claims, facts)

    assert validation.numeric_claim_count == 3
    assert validation.unsupported_numeric_claim_count == 2
    assert validation.unsupported_numeric_claim_rate == 2 / 3
    assert validation.valid is False
    assert any("numeric claim has no SourceRef" in error for error in validation.errors)


def test_numeric_validator_handles_percent_and_rejects_source_conflict() -> None:
    source_a = SourceRef(source_type="data_query", source_id="result-a")
    source_b = SourceRef(source_type="rag_evidence", source_id="C-b")
    content = ReportContentIR(
        section_key="assessment",
        title="评价",
        blocks=[
            ContentBlock(
                block_type="paragraph",
                text="风险比例为25%。",
                source_refs=[source_a],
            ),
            ContentBlock(
                block_type="paragraph",
                text="断层数量为15条。",
                source_refs=[source_a, source_b],
            ),
        ],
    )
    extraction = ClaimExtractor().extract(
        content,
        report_version_id="version-1",
        section_id="section-1",
    )
    facts = FactRegistry()
    facts.register(_fact("risk_ratio", 0.25, "比例", "data_query", "result-a"))
    facts.register(_fact("fault_count", 15, "条", "data_query", "result-a"))
    facts.register(_fact("fault_count", 14, "条", "rag_evidence", "C-b"))

    validation = NumericFactValidator().validate(extraction.claims, facts)

    assert validation.numeric_claim_count == 2
    assert validation.unsupported_numeric_claim_count == 1
    assert validation.claims[0].valid is True
    assert "source_conflict" in validation.claims[1].errors[0]
