from __future__ import annotations

from app.reporting.assembler import ReportDocumentIR
from app.reporting.citation_renderer import CitationRenderer
from app.reporting.domain import SourceRef
from app.reporting.registries import EvidenceRecord
from app.reporting.section_generator import ContentBlock


def _evidence(citation_id: str = "C1") -> EvidenceRecord:
    return EvidenceRecord(
        citation_id=citation_id,
        document_id="doc-1",
        document_title="地质规范",
        chunk_id="chunk-7",
        page_start=8,
        page_end=9,
        citation={"citation_id": citation_id, "source_version": "v2"},
        evidence={"content": "这是受控证据摘要。"},
        source_ref=SourceRef(
            source_type="rag_evidence",
            source_id=citation_id,
            source_version="v2",
        ),
    )


def test_citation_renderer_adds_stable_marker_and_traceable_appendix() -> None:
    document = ReportDocumentIR(
        blocks=[
            ContentBlock(
                block_type="paragraph",
                text="风险判断",
                citation_ids=["C1"],
            )
        ]
    )

    result = CitationRenderer().project(document, {"C1": _evidence()})

    assert result.status == "resolved"
    assert result.citation_ids == ["C1"]
    assert result.document is not None
    assert result.document.blocks[0].text == "[C1] 风险判断"
    appendix = "\n".join(item.text for item in result.document.blocks[1:])
    assert "地质规范" in appendix
    assert "doc-1" in appendix
    assert "chunk-7" in appendix
    assert "页码：8-9" in appendix
    assert "这是受控证据摘要。" in appendix


def test_unknown_body_marker_is_waiting_source_and_not_rendered() -> None:
    document = ReportDocumentIR(
        blocks=[ContentBlock(block_type="quote", text="[C404] 未知引用")]
    )

    result = CitationRenderer().project(document, {"C1": _evidence()})

    assert result.status == "waiting_source"
    assert result.document is None
    assert "C404" in result.errors[0]


def test_citation_projection_is_idempotent() -> None:
    document = ReportDocumentIR(
        blocks=[ContentBlock(block_type="paragraph", text="[C1] 内容")]
    )
    renderer = CitationRenderer()

    first = renderer.project(document, {"C1": _evidence()})
    assert first.document is not None
    second = renderer.project(first.document, {"C1": _evidence()})

    assert second.document is not None
    assert len(second.document.blocks) == len(first.document.blocks)
