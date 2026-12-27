from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from app.rag.schemas import ParsedDocument


class ParserInput(BaseModel):
    """Safe parser input backed by uploaded bytes, never a user-controlled path."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    document_id: str = Field(min_length=1)
    title: str = ""
    file_name: str = Field(min_length=1)
    file_type: str = Field(min_length=1)
    mime_type: str | None = None
    content: bytes = Field(repr=False)
    metadata: dict[str, object] = Field(default_factory=dict)


class BaseDocumentParser(ABC):
    """Stable parser contract; all vendor formats must emit ParsedDocument."""

    parser_type: ClassVar[str] = "base"
    parser_version: ClassVar[str] = "v1"
    supported_file_types: ClassVar[frozenset[str]] = frozenset()

    def can_parse(self, source: ParserInput) -> bool:
        return source.file_type.lower().lstrip(".") in self.supported_file_types

    @abstractmethod
    def parse(self, source: ParserInput) -> ParsedDocument:
        """Parse uploaded bytes into the QCopilot IR with source page mapping."""
