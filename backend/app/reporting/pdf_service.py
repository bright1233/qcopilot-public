"""Independent DOCX-to-PDF conversion with fail-closed DOCX preservation."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Protocol

from pydantic import Field

from app.core.config import Settings, get_settings
from app.reporting.domain import DomainModel


class PDFAdapterResult(DomainModel):
    success: bool
    output_path: str | None = None
    error: str | None = None


class PDFConversionAdapter(Protocol):
    name: str

    def convert(self, docx_path: Path, output_path: Path) -> PDFAdapterResult: ...


class LibreOfficeHeadlessAdapter:
    """Real LibreOffice backend; it never fabricates a PDF when unavailable."""

    name = "libreoffice_headless"

    def __init__(
        self,
        executable: str | None = None,
        *,
        timeout_seconds: int | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        configured = (
            executable if executable is not None else self.settings.libreoffice_executable
        )
        self.executable = self._resolve_executable(configured) or self._find_executable()
        self.timeout_seconds = timeout_seconds or self.settings.pdf_conversion_timeout_seconds

    @staticmethod
    def _resolve_executable(value: str | None) -> str | None:
        if not value:
            return None
        resolved = shutil.which(value)
        if resolved:
            return resolved
        path = Path(value)
        return str(path) if path.is_file() else None

    @staticmethod
    def _find_executable() -> str | None:
        candidates = [
            shutil.which("soffice"),
            shutil.which("libreoffice"),
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        ]
        for item in candidates:
            if item and Path(item).is_file():
                return item
        return None

    def convert(self, docx_path: Path, output_path: Path) -> PDFAdapterResult:
        if not self.executable:
            return PDFAdapterResult(
                success=False,
                error="LibreOffice/soffice is not installed or not discoverable",
            )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            self.executable,
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(output_path.parent),
            str(docx_path),
        ]
        try:
            completed = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                shell=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return PDFAdapterResult(success=False, error=f"LibreOffice execution failed: {exc}")
        generated = output_path.parent / f"{docx_path.stem}.pdf"
        if completed.returncode != 0 or not generated.is_file():
            details = (completed.stderr or completed.stdout or "conversion produced no PDF").strip()
            return PDFAdapterResult(success=False, error=details)
        if generated != output_path:
            generated.replace(output_path)
        return PDFAdapterResult(success=True, output_path=str(output_path))


class PDFConversionResult(DomainModel):
    status: str
    adapter: str
    docx_path: str
    pdf_path: str | None = None
    docx_preserved: bool = True
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)


class PDFConversionService:
    """Convert a successful DOCX independently and retain it on PDF failure."""

    def __init__(
        self,
        adapter: PDFConversionAdapter | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.adapter = adapter or LibreOfficeHeadlessAdapter(settings=self.settings)

    def convert(self, docx_path: str | Path, pdf_path: str | Path) -> PDFConversionResult:
        source = Path(docx_path)
        target = Path(pdf_path)
        if source.suffix.lower() != ".docx":
            return PDFConversionResult(
                status="failed",
                adapter=self.adapter.name,
                docx_path=str(source),
                error="PDF conversion input must be DOCX",
            )
        if target.suffix.lower() != ".pdf":
            return PDFConversionResult(
                status="failed",
                adapter=self.adapter.name,
                docx_path=str(source),
                error="PDF conversion output must be PDF",
            )
        if not source.is_file():
            return PDFConversionResult(
                status="failed",
                adapter=self.adapter.name,
                docx_path=str(source),
                error="DOCX artifact does not exist",
            )
        result = self.adapter.convert(source, target)
        if not result.success or not result.output_path:
            return PDFConversionResult(
                status="failed",
                adapter=self.adapter.name,
                docx_path=str(source),
                docx_preserved=source.is_file(),
                error=result.error or "PDF conversion failed",
                warnings=["DOCX artifact was preserved"],
            )
        output = Path(result.output_path)
        if not output.is_file() or output.stat().st_size == 0:
            return PDFConversionResult(
                status="failed",
                adapter=self.adapter.name,
                docx_path=str(source),
                docx_preserved=source.is_file(),
                error="PDF adapter reported success but produced no file",
                warnings=["DOCX artifact was preserved"],
            )
        if output.read_bytes()[:5] != b"%PDF-":
            return PDFConversionResult(
                status="failed",
                adapter=self.adapter.name,
                docx_path=str(source),
                docx_preserved=source.is_file(),
                error="PDF output header is invalid",
                warnings=["DOCX artifact was preserved"],
            )
        return PDFConversionResult(
            status="success",
            adapter=self.adapter.name,
            docx_path=str(source),
            pdf_path=str(output),
            docx_preserved=source.is_file(),
        )
