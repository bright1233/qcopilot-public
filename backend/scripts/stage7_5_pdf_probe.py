"""Run the real PDF fail-closed probe without fabricating a converter."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.reporting.pdf_service import (  # noqa: E402
    LibreOfficeHeadlessAdapter,
    PDFConversionService,
)

ROOT = Path(__file__).resolve().parents[2]
DOCX = ROOT / "runtime" / "stage75" / "artifacts" / "reports" / "report_run_fa4d75ac345242db.docx"
OUT = ROOT / "runtime" / "stage75" / "evidence"


def run() -> dict:
    if not DOCX.is_file():
        raise RuntimeError(f"real DOCX is missing: {DOCX}")
    target = OUT / "stage75-real-pdf-fail-closed.pdf"
    target.unlink(missing_ok=True)
    missing_adapter = LibreOfficeHeadlessAdapter(
        executable=r"C:\does-not-exist\soffice.exe",
        timeout_seconds=1,
    )
    result = PDFConversionService(adapter=missing_adapter).convert(DOCX, target)
    unsafe = PDFConversionService(
        adapter=LibreOfficeHeadlessAdapter(
            executable=r"C:\does-not-exist\soffice.exe --headless",
            timeout_seconds=1,
        )
    ).convert(DOCX, target)
    invalid_input = PDFConversionService(adapter=missing_adapter).convert(
        DOCX.with_suffix(".txt"), target
    )
    payload = {
        "runtime": "libreoffice_headless",
        "docx": str(DOCX),
        "missing_runtime": result.model_dump(mode="json"),
        "unsafe_executable": unsafe.model_dump(mode="json"),
        "invalid_input": invalid_input.model_dump(mode="json"),
        "gates": {
            "missing_runtime_failed_closed": result.status == "failed"
            and result.docx_preserved
            and not target.exists(),
            "unsafe_executable_failed_closed": unsafe.status == "failed"
            and unsafe.docx_preserved,
            "invalid_input_rejected": invalid_input.status == "failed",
            "docx_preserved": DOCX.is_file(),
            "no_fake_pdf": not target.exists(),
        },
        "admin_block": "BLOCKED_ADMIN: LibreOffice/soffice is not installed or not discoverable",
    }
    payload["overall"] = all(payload["gates"].values())
    output = OUT / "stage18-pdf-fail-closed.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=True, indent=2))
