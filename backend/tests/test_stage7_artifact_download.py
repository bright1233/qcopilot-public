from __future__ import annotations

import hashlib
from pathlib import Path

from app.reporting.artifact_download import validate_artifact_file


def test_download_validation_accepts_healthy_file_inside_report_root(tmp_path: Path) -> None:
    root = tmp_path / "reports"
    root.mkdir()
    path = root / "run.docx"
    content = b"controlled-report"
    path.write_bytes(content)

    result = validate_artifact_file(
        str(path),
        allowed_root=root,
        expected_checksum=hashlib.sha256(content).hexdigest(),
        expected_size=len(content),
    )

    assert result.status == "valid"
    assert result.path == str(path.resolve())


def test_download_validation_rejects_path_escape_and_checksum_mismatch(tmp_path: Path) -> None:
    root = tmp_path / "reports"
    root.mkdir()
    outside = tmp_path / "secret.docx"
    outside.write_bytes(b"secret")

    result = validate_artifact_file(
        str(outside),
        allowed_root=root,
        expected_checksum="wrong",
    )

    assert result.status == "invalid"
    assert any("outside" in error for error in result.errors)
    assert any("checksum" in error for error in result.errors)
