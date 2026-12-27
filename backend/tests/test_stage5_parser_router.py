from dataclasses import dataclass

from app.rag.parsers.base import BaseDocumentParser, ParserInput
from app.rag.parsers.router import ParserRouter
from app.rag.schemas import ParsedDocument, ParsedPage, ParserInfo


def _document(parser_type: str, quality: float = 1) -> ParsedDocument:
    return ParsedDocument(
        document_id="doc-1",
        title="报告",
        file_type="pdf",
        page_count=1,
        pages=[ParsedPage(page_number=1)],
        parser_info=ParserInfo(parser_type=parser_type, parser_version="v1", parse_quality=quality),
    )


@dataclass
class FakeParser(BaseDocumentParser):
    parser_type: str
    result: ParsedDocument | None = None
    error: Exception | None = None
    supported_file_types = frozenset({"pdf"})

    def parse(self, source: ParserInput) -> ParsedDocument:
        if self.error:
            raise self.error
        assert self.result is not None
        return self.result


def test_router_uses_mineru_for_scan_pdf_and_falls_back() -> None:
    source = ParserInput(
        document_id="doc-1",
        file_name="scan.pdf",
        file_type="pdf",
        content=b"not a pdf",
    )
    router = ParserRouter(
        [
            FakeParser("mineru", error=RuntimeError("OCR unavailable")),
            FakeParser("docling", result=_document("docling")),
            FakeParser("pymupdf", result=_document("pymupdf")),
        ]
    )

    execution = router.parse(source)

    assert execution.parser_used == "docling"
    assert execution.document.parser_info.fallback_count == 1
    assert any("mineru" in warning for warning in execution.document.parser_info.warnings)


def test_router_uses_docling_for_non_pdf() -> None:
    source = ParserInput(
        document_id="doc-2",
        file_name="report.docx",
        file_type="docx",
        content=b"docx",
    )
    router = ParserRouter([FakeParser("docling", result=_document("docling"))])
    decision = router.decide(source)
    assert decision.primary_parser == "docling"
    assert decision.reason == "structured office/web format"
