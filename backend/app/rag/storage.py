from __future__ import annotations

import hashlib
import re
from collections.abc import MutableMapping
from pathlib import Path
from typing import Protocol


class FileSecurityError(ValueError):
    pass


class FileStorage(Protocol):
    def put(self, file_id: str, content: bytes) -> None: ...

    def get(self, file_id: str) -> bytes: ...


class MemoryFileStorage:
    """Test/dev storage; business records keep file_id, never a local path."""

    def __init__(self, files: MutableMapping[str, bytes] | None = None) -> None:
        self.files = files if files is not None else {}

    def put(self, file_id: str, content: bytes) -> None:
        self.files[file_id] = bytes(content)

    def get(self, file_id: str) -> bytes:
        try:
            return self.files[file_id]
        except KeyError as exc:
            raise FileNotFoundError(file_id) from exc


class LocalFileStorage:
    """Managed persistent file storage keyed only by an opaque file ID."""

    _FILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, file_id: str) -> Path:
        if not self._FILE_ID.fullmatch(file_id):
            raise FileSecurityError("unsafe file ID")
        path = (self.root / file_id).resolve()
        if path.parent != self.root:
            raise FileSecurityError("file ID escapes managed storage")
        return path

    def put(self, file_id: str, content: bytes) -> None:
        self._path(file_id).write_bytes(bytes(content))

    def get(self, file_id: str) -> bytes:
        path = self._path(file_id)
        try:
            return path.read_bytes()
        except FileNotFoundError:
            raise FileNotFoundError(file_id) from None


class UploadValidator:
    MIME_BY_EXTENSION = {
        "pdf": {"application/pdf"},
        "docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
        "pptx": {"application/vnd.openxmlformats-officedocument.presentationml.presentation"},
        "md": {"text/markdown", "text/plain"},
        "markdown": {"text/markdown", "text/plain"},
        "html": {"text/html"},
        "htm": {"text/html"},
        "json": {"application/json", "text/json"},
    }

    def __init__(
        self,
        *,
        max_file_size_bytes: int = 100 * 1024 * 1024,
        max_uncompressed_bytes: int = 500 * 1024 * 1024,
        max_pages: int = 5000,
    ) -> None:
        self.max_file_size_bytes = max_file_size_bytes
        self.max_uncompressed_bytes = max_uncompressed_bytes
        self.max_pages = max_pages

    def validate(self, file_name: str, mime_type: str | None, content: bytes) -> str:
        normalized_name = file_name.replace("\\", "/") if file_name else ""
        if (
            not file_name
            or file_name != file_name.strip()
            or file_name != normalized_name.split("/")[-1]
        ):
            raise FileSecurityError("path traversal is not allowed")
        if ".." in file_name or not re.fullmatch(r"[^\x00]+", file_name):
            raise FileSecurityError("unsafe file name")
        if len(content) > self.max_file_size_bytes:
            raise FileSecurityError("file size limit exceeded")
        extension = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
        allowed_mimes = self.MIME_BY_EXTENSION.get(extension)
        if not allowed_mimes or (mime_type and mime_type not in allowed_mimes):
            raise FileSecurityError("MIME type is not allowed")
        self._validate_zip_bomb(content, extension)
        return extension

    def file_hash(self, content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    def _validate_zip_bomb(self, content: bytes, extension: str) -> None:
        if extension not in {"docx", "pptx"}:
            return
        import io
        import zipfile

        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                uncompressed = sum(item.file_size for item in archive.infolist())
                if uncompressed > self.max_uncompressed_bytes:
                    raise FileSecurityError("archive uncompressed size limit exceeded")
                if uncompressed > max(len(content) * 100, 1):
                    raise FileSecurityError("archive compression ratio is unsafe")
        except zipfile.BadZipFile as exc:
            raise FileSecurityError("office archive is invalid") from exc
