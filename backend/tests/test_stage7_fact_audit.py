from __future__ import annotations

from app.reporting.assembler import ReportDocumentIR
from app.reporting.domain import ReportFact, SourceRef
from app.reporting.fact_audit import FactAuditRenderer
from app.reporting.registries import FactRegistry
from app.reporting.section_generator import ContentBlock, ReportContentIR


def _fact(value: int, key: str = "monitoring_count") -> ReportFact:
    return ReportFact(
        report_version_id="version-1",
        fact_key=key,
        value=value,
        unit="个",
        value_type="integer",
        source_type="data_query",
        source_ref=SourceRef(source_type="data_query", source_id="result-1"),
    )


def _document(text: str) -> ReportDocumentIR:
    section = ReportContentIR(
        section_key="overview",
        title="项目概况",
        blocks=[
            ContentBlock(
                block_type="paragraph",
                text=text,
                source_refs=[SourceRef(source_type="data_query", source_id="result-1")],
            )
        ],
    )
    return ReportDocumentIR(blocks=list(section.blocks), sections=[section])


def test_fact_audit_accepts_supported_numeric_claim_and_writes_trace() -> None:
    result = FactAuditRenderer().audit(_document("监测点数量：15 个"), [_fact(15)])

    assert result.status == "resolved"
    assert result.numeric_validation.unsupported_numeric_claim_rate == 0
    assert result.document is not None
    assert any("数值事实审计表" in item.text for item in result.document.blocks)
    assert any(_fact(15).id != item.text for item in result.document.blocks)


def test_fact_audit_rejects_numeric_claim_without_matching_fact() -> None:
    result = FactAuditRenderer().audit(_document("监测点数量：15 个"), [_fact(14)])

    assert result.status == "waiting_source"
    assert result.document is None
    assert result.numeric_validation.unsupported_numeric_claim_rate == 1


def test_fact_audit_rejects_same_fact_key_source_conflict() -> None:
    registry = FactRegistry()
    registry.register(_fact(15))
    registry.register(
        ReportFact(
            report_version_id="version-1",
            fact_key="monitoring_count",
            value=14,
            unit="个",
            value_type="integer",
            source_type="data_query",
            source_ref=SourceRef(source_type="data_query", source_id="result-2"),
        )
    )

    result = FactAuditRenderer().audit(_document("监测点数量：15 个"), registry)

    assert result.status == "waiting_source"
    assert any("source_conflict" in error for error in result.errors)
