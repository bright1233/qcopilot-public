from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.rag.schemas import DocumentElement, ParsedDocument


class ChunkConfig(BaseModel):
    max_tokens: int = Field(default=512, ge=32)
    min_tokens: int = Field(default=40, ge=1)
    overlap: int = Field(default=64, ge=0)
    merge_peers: bool = True
    parent_max_tokens: int = Field(default=2048, ge=64)
    table_max_rows: int = Field(default=20, ge=1)
    chars_per_token: int = Field(default=4, ge=1, le=8)

    @model_validator(mode="after")
    def validate_ranges(self) -> ChunkConfig:
        if self.min_tokens > self.max_tokens:
            raise ValueError("min_tokens must not exceed max_tokens")
        if self.overlap >= self.max_tokens:
            raise ValueError("overlap must be smaller than max_tokens")
        return self


class ChunkDraft(BaseModel):
    id: str
    knowledge_base_id: str
    document_id: str
    knowledge_version_id: str | None = None
    parent_chunk_id: str | None = None
    chunk_type: str
    content: str
    contextualized_content: str
    token_count: int = Field(ge=0)
    heading_path: list[str] = Field(default_factory=list)
    page_start: int | None = Field(default=None, ge=1)
    page_end: int | None = Field(default=None, ge=1)
    source_element_ids: list[str] = Field(default_factory=list)
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    content_hash: str


class ChunkingEngine:
    def __init__(self, config: ChunkConfig | None = None) -> None:
        self.config = config or ChunkConfig()

    def build(
        self,
        document: ParsedDocument,
        *,
        knowledge_base_id: str,
        knowledge_version_id: str | None = None,
    ) -> list[ChunkDraft]:
        groups = self._groups(document)
        drafts: list[ChunkDraft] = []
        parent_ids: dict[tuple[str, ...], str] = {}
        for heading_path, elements in groups.items():
            parent = self._parent_chunk(
                document,
                knowledge_base_id,
                knowledge_version_id,
                heading_path,
                elements,
            )
            parent_ids[heading_path] = parent.id
            drafts.append(parent)
            for element in elements:
                if element.element_type == "table":
                    drafts.extend(
                        self._table_chunks(
                            document,
                            knowledge_base_id,
                            knowledge_version_id,
                            parent.id,
                            heading_path,
                            element,
                        )
                    )
                elif element.element_type == "figure":
                    figure_chunk = self._figure_chunk(
                        document,
                        knowledge_base_id,
                        knowledge_version_id,
                        parent.id,
                        heading_path,
                        element,
                    )
                    if figure_chunk is not None:
                        drafts.append(figure_chunk)
            text_elements = [
                element
                for element in elements
                if element.element_type
                not in {"table", "figure", "header", "footer", "page_number"}
            ]
            drafts.extend(
                self._text_chunks(
                    document,
                    knowledge_base_id,
                    knowledge_version_id,
                    parent.id,
                    heading_path,
                    text_elements,
                )
            )
        return drafts

    def _groups(self, document: ParsedDocument) -> dict[tuple[str, ...], list[DocumentElement]]:
        groups: dict[tuple[str, ...], list[DocumentElement]] = defaultdict(list)
        for element in document.elements:
            heading_path = tuple(element.heading_path)
            if element.element_type == "heading" and not heading_path:
                heading_path = (element.text.strip(),)
            groups[heading_path].append(element)
        if not groups and document.pages:
            groups[()] = []
        return groups

    def _parent_chunk(
        self,
        document: ParsedDocument,
        knowledge_base_id: str,
        knowledge_version_id: str | None,
        heading_path: tuple[str, ...],
        elements: list[DocumentElement],
    ) -> ChunkDraft:
        content = "\n".join(element.text for element in elements if element.text).strip()
        content = self._truncate(content, self.config.parent_max_tokens)
        source_ids = [element.element_id for element in elements]
        return self._draft(
            document,
            knowledge_base_id,
            knowledge_version_id,
            chunk_type="parent_chunk",
            content=content,
            contextualized_content=self._contextualize(heading_path, content),
            heading_path=list(heading_path),
            elements=elements,
            source_ids=source_ids,
            metadata={"role": "parent_context"},
        )

    def _text_chunks(
        self,
        document: ParsedDocument,
        knowledge_base_id: str,
        knowledge_version_id: str | None,
        parent_id: str,
        heading_path: tuple[str, ...],
        elements: list[DocumentElement],
    ) -> list[ChunkDraft]:
        if not elements:
            return []
        pieces: list[tuple[str, DocumentElement]] = []
        for element in elements:
            if element.text.strip():
                pieces.append((element.text.strip(), element))
        chunks: list[ChunkDraft] = []
        buffer_text = ""
        buffer_elements: list[DocumentElement] = []
        for text, element in pieces:
            candidate = f"{buffer_text}\n{text}".strip() if buffer_text else text
            if buffer_text and self._tokens(candidate) > self.config.max_tokens:
                chunks.append(
                    self._text_draft(
                        document,
                        knowledge_base_id,
                        knowledge_version_id,
                        parent_id,
                        heading_path,
                        buffer_text,
                        buffer_elements,
                    )
                )
                overlap = self._tail(buffer_text, self.config.overlap)
                buffer_text = f"{overlap}\n{text}".strip() if overlap else text
                buffer_elements = [element]
            else:
                buffer_text = candidate
                buffer_elements.append(element)
        if buffer_text:
            if (
                chunks
                and self.config.merge_peers
                and self._tokens(buffer_text) < self.config.min_tokens
            ):
                previous = chunks[-1]
                merged = f"{previous.content}\n{buffer_text}".strip()
                chunks[-1] = previous.model_copy(
                    update={
                        "content": self._truncate(merged, self.config.max_tokens),
                        "contextualized_content": self._contextualize(heading_path, merged),
                        "token_count": self._tokens(merged),
                        "page_end": max(
                            previous.page_end or 1,
                            max(
                                element.page_end or element.page_start
                                for element in buffer_elements
                            ),
                        ),
                        "source_element_ids": previous.source_element_ids
                        + [element.element_id for element in buffer_elements],
                    }
                )
            else:
                chunks.append(
                    self._text_draft(
                        document,
                        knowledge_base_id,
                        knowledge_version_id,
                        parent_id,
                        heading_path,
                        buffer_text,
                        buffer_elements,
                    )
                )
        return chunks

    def _table_chunks(
        self,
        document: ParsedDocument,
        knowledge_base_id: str,
        knowledge_version_id: str | None,
        parent_id: str,
        heading_path: tuple[str, ...],
        element: DocumentElement,
    ) -> list[ChunkDraft]:
        payload = element.table_json or {}
        headers = payload.get("headers") or payload.get("columns") or []
        rows = payload.get("rows") or payload.get("data") or []
        if not isinstance(headers, list):
            headers = [str(headers)]
        if not isinstance(rows, list):
            rows = []
        table_title = str(payload.get("table_title") or element.text or "")
        units = payload.get("units") or payload.get("unit") or ""
        chunks: list[ChunkDraft] = []
        for offset in range(0, max(len(rows), 1), self.config.table_max_rows):
            batch = rows[offset : offset + self.config.table_max_rows]
            lines = [table_title, f"表头：{' | '.join(map(str, headers))}"]
            if units:
                lines.append(f"单位：{units}")
            lines.extend(f"行：{' | '.join(map(str, row))}" for row in batch)
            content = "\n".join(line for line in lines if line).strip()
            chunks.append(
                self._draft(
                    document,
                    knowledge_base_id,
                    knowledge_version_id,
                    chunk_type="table_chunk",
                    content=content,
                    contextualized_content=self._contextualize(heading_path, content),
                    heading_path=list(heading_path),
                    elements=[element],
                    source_ids=[element.element_id],
                    metadata={
                        "table_title": table_title,
                        "headers": headers,
                        "rows": batch,
                        "units": units,
                        "section": list(heading_path),
                    },
                )
            )
        return chunks

    def _figure_chunk(
        self,
        document: ParsedDocument,
        knowledge_base_id: str,
        knowledge_version_id: str | None,
        parent_id: str,
        heading_path: tuple[str, ...],
        element: DocumentElement,
    ) -> ChunkDraft | None:
        caption = element.text.strip()
        # PDF adapters may emit image placeholders with only a generated
        # reference (for example ``pdf-page-3-image-42``).  Those records
        # carry no searchable meaning and should not become RAG chunks.
        if not caption:
            return None
        return self._draft(
            document,
            knowledge_base_id,
            knowledge_version_id,
            chunk_type="figure_caption_chunk",
            content=caption,
            contextualized_content=self._contextualize(heading_path, caption),
            heading_path=list(heading_path),
            elements=[element],
            source_ids=[element.element_id],
            metadata={
                "figure_ref": element.figure_ref,
                "page": element.page_start,
                "indexable": True,
            },
        )

    def _text_draft(
        self,
        document: ParsedDocument,
        knowledge_base_id: str,
        knowledge_version_id: str | None,
        parent_id: str,
        heading_path: tuple[str, ...],
        content: str,
        elements: list[DocumentElement],
    ) -> ChunkDraft:
        return self._draft(
            document,
            knowledge_base_id,
            knowledge_version_id,
            chunk_type="child_chunk",
            content=self._truncate(content, self.config.max_tokens),
            contextualized_content=self._contextualize(heading_path, content),
            heading_path=list(heading_path),
            elements=elements,
            source_ids=[element.element_id for element in elements],
            metadata={"role": "retrieval_child"},
        ).model_copy(update={"parent_chunk_id": parent_id})

    def _draft(
        self,
        document: ParsedDocument,
        knowledge_base_id: str,
        knowledge_version_id: str | None,
        *,
        chunk_type: str,
        content: str,
        contextualized_content: str,
        heading_path: list[str],
        elements: list[DocumentElement],
        source_ids: list[str],
        metadata: dict[str, Any],
    ) -> ChunkDraft:
        page_start = min((element.page_start for element in elements), default=None)
        page_end = max(
            (element.page_end or element.page_start for element in elements),
            default=page_start,
        )
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        digest = hashlib.sha256(
            f"{document.document_id}|{chunk_type}|{page_start}|{','.join(source_ids)}|{content}".encode()
        ).hexdigest()[:24]
        return ChunkDraft(
            id=f"chunk_{digest}",
            knowledge_base_id=knowledge_base_id,
            document_id=document.document_id,
            knowledge_version_id=knowledge_version_id,
            chunk_type=chunk_type,
            content=content,
            contextualized_content=contextualized_content,
            token_count=self._tokens(content),
            heading_path=heading_path,
            page_start=page_start,
            page_end=page_end,
            source_element_ids=source_ids,
            metadata_json=metadata,
            content_hash=content_hash,
        )

    def _tokens(self, text: str) -> int:
        return max(1, (len(text) + self.config.chars_per_token - 1) // self.config.chars_per_token)

    def _truncate(self, text: str, max_tokens: int) -> str:
        limit = max_tokens * self.config.chars_per_token
        return text if len(text) <= limit else text[:limit].rstrip() + "…"

    def _tail(self, text: str, tokens: int) -> str:
        limit = tokens * self.config.chars_per_token
        return text[-limit:].lstrip() if limit else ""

    @staticmethod
    def _contextualize(heading_path: tuple[str, ...] | list[str], content: str) -> str:
        prefix = " > ".join(heading_path)
        return f"章节：{prefix}\n{content}" if prefix else content
