from app.rag.metadata import GeologyLexicon, GeologyMetadataExtractor
from app.rag.schemas import DocumentElement, ParsedDocument, ParsedPage, ParsedSection, ParserInfo


def _document() -> ParsedDocument:
    elements = [
        DocumentElement(
            element_id="e1",
            element_type="paragraph",
            text="ZK101 见 Au 矿化，样品 22X23-03 位于 F12 断层，地层为 J3l，伴随硅化。",
            page_start=2,
        )
    ]
    return ParsedDocument(
        document_id="doc-1",
        title="焦家金矿详查报告",
        file_type="pdf",
        page_count=2,
        pages=[ParsedPage(page_number=1), ParsedPage(page_number=2, element_ids=["e1"])],
        sections=[
            ParsedSection(
                section_id="s1",
                title="第四章 矿体地质",
                level=1,
                heading_path=["第四章 矿体地质"],
                page_start=2,
                element_ids=["e1"],
            )
        ],
        elements=elements,
        parser_info=ParserInfo(parser_type="test", parser_version="v1"),
    )


def test_lexicon_expands_geology_aliases() -> None:
    lexicon = GeologyLexicon()
    expanded = lexicon.expand("金矿断裂")
    assert any("Au" in value for value in expanded)
    assert any("断层" in value for value in expanded)
    assert lexicon.normalize("金") == "Au"


def test_metadata_extractor_uses_text_evidence_and_priority() -> None:
    result = GeologyMetadataExtractor().extract(
        _document(),
        structured_metadata={"project": "Project-A", "report_name": "结构化报告"},
        llm_extractor=lambda _: {
            "deposit_name": ["焦家金矿"],
            "region": ["不存在的区域"],
        },
    )

    assert result.metadata.project == "Project-A"
    assert result.metadata.report_name == "结构化报告"
    assert "ZK101" in result.metadata.borehole_id
    assert "22X23-03" in result.metadata.sample_id
    assert "J3l" in result.metadata.formation
    assert "F12" in result.metadata.fault
    assert "硅化" in result.metadata.alteration
    assert "焦家金矿" in result.metadata.deposit_name
    assert any(item.value == "不存在的区域" for item in result.inferred_metadata)
