from app.rag.cleaner import DocumentCleaner, GeologyTextNormalizer
from app.rag.schemas import DocumentElement, ParsedDocument, ParsedPage, ParserInfo
from app.rag.structure import StructureParser


def _document() -> ParsedDocument:
    elements = [
        DocumentElement(element_id="e1", element_type="paragraph", text="报告页眉", page_start=1),
        DocumentElement(
            element_id="e2",
            element_type="paragraph",
            text="第四章 矿体地质",
            page_start=1,
        ),
        DocumentElement(
            element_id="e3",
            element_type="paragraph",
            text="4.2 矿体特征",
            page_start=1,
        ),
        DocumentElement(
            element_id="e4",
            element_type="paragraph",
            text="ZK101 见 Au 3.2 g/t，受 NE35° 断裂控制，地层为 J3l。",
            page_start=1,
        ),
    ]
    return ParsedDocument(
        document_id="doc-1",
        title="报告",
        file_type="pdf",
        page_count=2,
        pages=[
            ParsedPage(
                page_number=1,
                element_ids=[element.element_id for element in elements],
                text="报告页眉\n正文\n页码",
            ),
            ParsedPage(page_number=2, text="报告页眉\n正文 2\n页码"),
        ],
        elements=elements,
        parser_info=ParserInfo(parser_type="test", parser_version="v1"),
    )


def test_geology_normalizer_preserves_exact_domain_tokens() -> None:
    value = GeologyTextNormalizer().normalize("Au\n g/t; NE35°; ZK101; 22X23-03; J3l; F12; Cu")
    assert "Au" in value
    assert "g/t" in value
    assert "NE35°" in value
    assert "ZK101" in value
    assert "22X23-03" in value
    assert "J3l" in value
    assert "F12" in value
    assert "Cu" in value


def test_cleaner_removes_only_repeated_page_edges() -> None:
    cleaned = DocumentCleaner().clean(_document())
    assert cleaned.pages[0].text == "正文"
    assert cleaned.pages[1].text == "正文 2"
    assert "ZK101" in cleaned.elements[-1].text


def test_structure_parser_builds_heading_path_parent_and_sections() -> None:
    parsed = StructureParser().parse(DocumentCleaner().clean(_document()))
    assert parsed.elements[1].element_type == "heading"
    assert parsed.elements[2].heading_path == ["第四章 矿体地质", "4.2 矿体特征"]
    assert parsed.elements[3].parent_id == "e3"
    assert parsed.sections[1].parent_id == parsed.sections[0].section_id
    assert parsed.sections[1].page_start == 1
