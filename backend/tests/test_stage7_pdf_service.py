from __future__ import annotations

from pathlib import Path

from app.reporting.pdf_service import (
    LibreOfficeHeadlessAdapter,
    PDFAdapterResult,
    PDFConversionService,
)


class FixturePDFAdapter:
    name = "fixture-real-format-adapter"

    def convert(self, docx_path: Path, output_path: Path) -> PDFAdapterResult:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"%PDF-1.7\nfixture content\n%%EOF")
        return PDFAdapterResult(success=True, output_path=str(output_path))


def test_pdf_service_converts_independently_and_preserves_docx(tmp_path: Path) -> None:
    docx = tmp_path / "report.docx"
    pdf = tmp_path / "export" / "report.pdf"
    docx.write_bytes(b"real docx artifact")

    result = PDFConversionService(adapter=FixturePDFAdapter()).convert(docx, pdf)

    assert result.status == "success"
    assert result.pdf_path == str(pdf)
    assert result.docx_preserved is True
    assert docx.read_bytes() == b"real docx artifact"
    assert pdf.read_bytes().startswith(b"%PDF-")


def test_pdf_service_fail_closed_when_libreoffice_is_unavailable(tmp_path: Path) -> None:
    docx = tmp_path / "report.docx"
    pdf = tmp_path / "report.pdf"
    docx.write_bytes(b"real docx artifact")
    adapter = LibreOfficeHeadlessAdapter(executable=r"C:\does-not-exist\soffice.exe")

    result = PDFConversionService(adapter=adapter).convert(docx, pdf)

    assert result.status == "failed"
    assert result.docx_preserved is True
    assert docx.exists()
    assert not pdf.exists()
    assert "DOCX artifact was preserved" in result.warnings


def test_pdf_adapter_does_not_report_an_unavailable_path_as_ready() -> None:
    adapter = LibreOfficeHeadlessAdapter(executable=r"C:\does-not-exist\soffice.exe")

    assert adapter.executable is None
