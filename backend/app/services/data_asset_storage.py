from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings


class DataAssetStorageError(ValueError):
    """Raised when an uploaded data asset violates the managed storage policy."""


_SAFE_ASSET_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


def _default_root(config: Settings | None = None) -> Path:
    runtime_settings = config or get_settings()
    if runtime_settings.data_asset_root:
        return Path(runtime_settings.data_asset_root)
    if runtime_settings.workflow_artifact_root:
        return Path(runtime_settings.workflow_artifact_root) / "data-assets"
    return Path(".qcopilot-data-assets")


def _safe_asset_id(asset_id: str) -> str:
    if not _SAFE_ASSET_ID.fullmatch(asset_id):
        raise DataAssetStorageError("invalid data asset id")
    return asset_id


def _safe_filename(filename: str) -> str:
    name = Path(filename or "upload.bin").name
    name = _SAFE_FILENAME.sub("_", name).strip(" .") or "upload.bin"
    return name[:255]


class DataAssetStorage:
    """Project-independent managed storage for uploaded data asset bytes.

    The database stores only metadata and a logical ``data-asset://`` URI. The
    filesystem path is resolved from the validated asset ID, so user input
    cannot select an arbitrary local path.
    """

    def __init__(self, root: Path | None = None, *, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._storage_root_configured = bool(
            root
            or self.settings.data_asset_root.strip()
            or self.settings.workflow_artifact_root.strip()
        )
        self.root = root or _default_root(self.settings)
        # Keep imports safe so readiness can report a useful failure. A
        # production request still fails closed through _ensure_ready.
        if self._storage_root_configured or not self.settings.is_production_runtime:
            self.root.mkdir(parents=True, exist_ok=True)

    def _ensure_ready(self) -> None:
        if self.settings.is_production_runtime and not self._storage_root_configured:
            raise DataAssetStorageError(
                "production data asset storage root is not configured; "
                "set QCOPILOT_DATA_ASSET_ROOT or QCOPILOT_ARTIFACT_ROOT"
            )

    def put_bytes(
        self,
        content: bytes,
        *,
        asset_id: str,
        filename: str,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        self._ensure_ready()
        safe_asset_id = _safe_asset_id(asset_id)
        if len(content) > self.settings.data_asset_max_file_size_bytes:
            raise DataAssetStorageError("uploaded file exceeds the configured size limit")
        safe_filename = _safe_filename(filename)
        suffix = Path(safe_filename).suffix.lower()[:16]
        target = self.root / f"{safe_asset_id}{suffix}"
        for existing in self.root.glob(f"{safe_asset_id}.*"):
            if existing != target:
                existing.unlink(missing_ok=True)
        temporary = self.root / f".{safe_asset_id}.uploading"
        temporary.write_bytes(content)
        temporary.replace(target)
        checksum = hashlib.sha256(content).hexdigest()
        return {
            "filename": safe_filename,
            "content_type": content_type or "application/octet-stream",
            "size_bytes": len(content),
            "checksum": checksum,
            "storage_uri": f"data-asset://{safe_asset_id}",
        }

    def path_for(self, asset_id: str) -> Path:
        self._ensure_ready()
        safe_asset_id = _safe_asset_id(asset_id)
        candidates = [
            item
            for item in self.root.glob(f"{safe_asset_id}.*")
            if item.is_file() and item.name != f".{safe_asset_id}.uploading"
        ]
        if not candidates:
            raise FileNotFoundError(asset_id)
        return candidates[0]

    def path_for_asset(self, asset_id: str, filename: str | None = None) -> Path:
        """Resolve an uploaded or pre-seeded managed asset.

        Uploaded files are stored as ``<asset_id>.<suffix>``.  The real
        project seed also registers immutable source files that already live
        in the managed root under their verified filename (for example
        ``hongya_hazard_points_geojson.geojson``).  Resolution stays inside
        ``self.root`` and never accepts a caller-selected directory.
        """

        self._ensure_ready()
        try:
            return self.path_for(asset_id)
        except FileNotFoundError:
            pass

        if not filename:
            raise FileNotFoundError(asset_id)
        candidate_name = Path(filename).name
        if candidate_name != filename or candidate_name in {"", ".", ".."}:
            raise DataAssetStorageError("invalid managed asset filename")
        candidate = self.root / _safe_filename(candidate_name)
        if candidate.is_file() and candidate.resolve().parent == self.root.resolve():
            return candidate
        raise FileNotFoundError(asset_id)

    def delete(self, asset_id: str) -> None:
        self._ensure_ready()
        safe_asset_id = _safe_asset_id(asset_id)
        for item in self.root.glob(f"{safe_asset_id}.*"):
            if item.is_file():
                item.unlink(missing_ok=True)


data_asset_storage = DataAssetStorage()
