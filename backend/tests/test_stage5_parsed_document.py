import pytest
from pydantic import ValidationError

from app.rag.parsers.base import BaseDocumentParser, ParserInput
from app.rag.schemas import (
    DocumentElement,
    ParsedDocument,
    ParsedPage,
    ParsedSection,
    ParserInfo,
)


def _parsed_document() -> ParsedDocument:
    heading = DocumentElement(
        element_id="el-1",
        element_type="heading",
        text="第四章 矿体地质",
        page_start=1,
        heading_path=["第四章 矿体地质"],
    )
    paragraph = DocumentElement(
        element_id="el-2",
        element_type="paragraph",
        text="Ⅰ号矿体受NE35°断裂控制。",
        page_start=1,
        heading_path=["第四章 矿体地质", "4.2 矿体特征"],
        parent_id="el-1",
        confidence=0.99,
    )
    return ParsedDocument(
        document_id="doc-1",
        title="详查报告",
        file_type="pdf",
        page_count=1,
        pages=[ParsedPage(page_number=1, element_ids=["el-1", "el-2"])],
        sections=[
            ParsedSection(
                section_id="section-1",
                title="第四章 矿体地质",
                level=1,
                heading_path=["第四章 矿体地质"],
                page_start=1,
                element_ids=["el-1", "el-2"],
            )
        ],
        elements=[heading, paragraph],
        parser_info=ParserInfo(parser_type="test", parser_version="v1", parse_quality=1),
    )


def test_parsed_document_preserves_page_and_element_traceability() -> None:
    document = _parsed_document()
    assert document.elements[1].text == "Ⅰ号矿体受NE35°断裂控制。"
    assert document.elements[1].page_start == 1
    assert document.elements[1].heading_path[-1] == "4.2 矿体特征"
    assert document.pages[0].element_ids == ["el-1", "el-2"]


def test_parsed_document_rejects_broken_page_map() -> None:
    with pytest.raises(ValidationError, match="contiguous"):
        ParsedDocument(
            document_id="doc-1",
            title="broken",
            file_type="pdf",
            page_count=2,
            pages=[ParsedPage(page_number=1)],
            parser_info=ParserInfo(parser_type="test", parser_version="v1"),
        )


def test_base_parser_uses_bytes_and_declares_capabilities() -> None:
    class TestParser(BaseDocumentParser):
        parser_type = "test"
        supported_file_types = frozenset({"pdf"})

        def parse(self, source: ParserInput) -> ParsedDocument:
            assert source.content == b"uploaded content"
            return _parsed_document()

    parser = TestParser()
    source = ParserInput(
        document_id="doc-1",
        file_name="report.pdf",
        file_type="pdf",
        content=b"uploaded content",
    )
    assert parser.can_parse(source)
    assert parser.parse(source).parser_info.parser_type == "test"


def test_invalid_element_type_is_rejected() -> None:
    with pytest.raises(ValidationError):
        DocumentElement(element_id="bad", element_type="unknown", page_start=1)
