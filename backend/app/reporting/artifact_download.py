"""Safe validation for report Artifact download paths."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from pydantic import Field

from app.reporting.domain import DomainModel

DownloadValidationStatus = Literal["valid", "invalid"]


class ArtifactDownloadValidation(DomainModel):
    status: DownloadValidationStatus
    path: str = ""
    checksum: str = ""
    size_bytes: int = 0
    errors: list[str] = Field(default_factory=list)


def validate_artifact_file(
    managed_path: str | None,
    *,
    allowed_root: str | Path,
    expected_checksum: str | None = None,
    expected_size: int | None = None,
) -> ArtifactDownloadValidation:
    if not managed_path:
        return ArtifactDownloadValidation(
            status="invalid",
            errors=["managed artifact path is missing"],
        )
    root = Path(allowed_root).resolve()
    path = Path(managed_path).resolve()
    errors: list[str] = []
    try:
        path.relative_to(root)
    except ValueError:
        errors.append("artifact path is outside the controlled report root")
    if not path.is_file():
        errors.append("artifact file does not exist")
        return ArtifactDownloadValidation(status="invalid", path=str(path), errors=errors)
    size_bytes = path.stat().st_size
    checksum = hashlib.sha256(path.read_bytes()).hexdigest()
    if expected_size is not None and size_bytes != int(expected_size):
        errors.append("artifact size checksum mismatch")
    if expected_checksum and checksum != expected_checksum:
        errors.append("artifact checksum mismatch")
    return ArtifactDownloadValidation(
        status="valid" if not errors else "invalid",
        path=str(path),
        checksum=checksum,
        size_bytes=size_bytes,
        errors=errors,
    )
