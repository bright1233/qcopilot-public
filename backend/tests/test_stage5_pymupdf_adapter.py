import pytest

from app.rag.parsers.base import ParserInput
from app.rag.parsers.pymupdf_adapter import PyMuPDFParser


def _pdf_bytes(*texts: str) -> bytes:
    fitz = pytest.importorskip("fitz")
    document = fitz.open()
    for value in texts:
        page = document.new_page()
        page.insert_text((72, 72), value)
    content = document.tobytes()
    document.close()
    return content


def test_pymupdf_parser_preserves_page_mapping_and_bbox() -> None:
    source = ParserInput(
        document_id="doc-1",
        title="报告",
        file_name="report.pdf",
        file_type="pdf",
        content=_pdf_bytes("ZK101 and F12 fault.", "J3l mineralization record."),
    )

    parsed = PyMuPDFParser().parse(source)

    assert parsed.page_count == 2
    assert parsed.parser_info.parse_quality == 1
    assert parsed.pages[0].text.strip() == "ZK101 and F12 fault."
    assert parsed.elements[0].page_start == 1
    assert parsed.elements[0].bbox is not None


def test_pymupdf_page_verification_checks_original_pdf_text() -> None:
    content = _pdf_bytes("ZK101 and F12 fault.")
    source = ParserInput(
        document_id="doc-1",
        file_name="report.pdf",
        file_type="pdf",
        content=content,
    )

    assert PyMuPDFParser.verify_page(source, 1, "ZK101 and F12 fault").verified
    assert not PyMuPDFParser.verify_page(source, 2, "ZK101").verified
    assert not PyMuPDFParser.verify_page(source, 1, "不存在的内容").verified


def test_pymupdf_parser_marks_scan_like_page_as_low_quality() -> None:
    source = ParserInput(
        document_id="doc-2",
        file_name="scan.pdf",
        file_type="pdf",
        content=_pdf_bytes(""),
    )
    parsed = PyMuPDFParser().parse(source)
    assert parsed.page_count == 1
    assert parsed.parser_info.parse_quality == 0
