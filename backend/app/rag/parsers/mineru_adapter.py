from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from app.rag.parsers.base import BaseDocumentParser, ParserInput
from app.rag.schemas import (
    BBox,
    DocumentElement,
    ParsedDocument,
    ParsedPage,
    ParsedSection,
    ParserInfo,
)


class MineruParser(BaseDocumentParser):
    """Adapter for MinerU JSON/Markdown output.

    The adapter intentionally accepts a runner callback. MinerU is an optional,
    heavyweight OCR/layout runtime; when it is installed the callback can run
    it, while tests and deployments can feed its generated JSON/Markdown
    without coupling retrieval to MinerU's private object model.
    """

    parser_type = "mineru"
    parser_version = "v1"
    supported_file_types = frozenset({"pdf", "json", "md", "markdown"})

    def __init__(self, runner: Callable[[ParserInput], Any] | None = None) -> None:
        self._runner = runner

    def parse(self, source: ParserInput) -> ParsedDocument:
        output = self._runner(source) if self._runner else self._decode_uploaded_output(source)
        if isinstance(output, dict):
            return self._from_json(source, output)
        if isinstance(output, bytes):
            output = output.decode("utf-8")
        if isinstance(output, str):
            return self._from_markdown(source, output)
        raise TypeError("MinerU output must be a dict, JSON bytes, or Markdown string")

    @staticmethod
    def _decode_uploaded_output(source: ParserInput) -> Any:
        payload = source.content.lstrip()
        if source.file_type.lower().lstrip(".") in {"json"} or payload.startswith(b"{"):
            try:
                return json.loads(source.content.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("MinerU JSON output is invalid") from exc
        if source.file_type.lower().lstrip(".") in {"md", "markdown"}:
            return source.content.decode("utf-8")
        raise RuntimeError("MinerU runtime is not configured for raw PDF input")

    def _from_json(self, source: ParserInput, payload: dict[str, Any]) -> ParsedDocument:
        pages = payload.get("pdf_info") or payload.get("pages") or payload.get("page_info") or []
        if isinstance(pages, dict):
            pages = [dict(value, page_idx=key) for key, value in pages.items()]
        elements: list[DocumentElement] = []
        page_elements: dict[int, list[str]] = defaultdict(list)
        headings: list[tuple[str, str, int, int]] = []
        warnings: list[str] = []
        heading_stack: list[str] = []

        for page_index, page in enumerate(pages):
            if "page_idx" in page:
                page_number = int(page["page_idx"]) + 1
            else:
                page_number = self._page_number(page.get("page_no", page_index + 1))
            blocks = page.get("para_blocks") or page.get("blocks") or page.get("elements") or []
            for block_index, block in enumerate(blocks, start=1):
                element_id = str(
                    block.get("id")
                    or block.get("element_id")
                    or f"p{page_number}-el{block_index:04d}"
                )
                block_type = str(block.get("type") or block.get("block_type") or "text").lower()
                element_type = self._element_type(block_type)
                text = self._block_text(block)
                level = self._heading_level(block)
                if element_type == "heading":
                    heading_stack = heading_stack[: level - 1]
                    heading_stack.append(text)
                    headings.append((element_id, text, level, page_number))
                element = DocumentElement(
                    element_id=element_id,
                    element_type=element_type,
                    text=text,
                    page_start=page_number,
                    page_end=page_number,
                    bbox=self._bbox(block.get("bbox")),
                    heading_path=list(heading_stack),
                    table_json=self._table_json(block) if element_type == "table" else None,
                    figure_ref=str(block.get("id")) if element_type == "figure" else None,
                    confidence=self._confidence(block),
                )
                elements.append(element)
                page_elements[page_number].append(element_id)
                if not text:
                    warnings.append(f"{element_id} has no text")

        page_count = max(page_elements, default=0)
        if not page_count and source.content:
            page_count = 1
        parsed_pages = [
            ParsedPage(
                page_number=number,
                element_ids=page_elements.get(number, []),
                text="\n".join(
                    element.text
                    for element in elements
                    if element.page_start <= number <= (element.page_end or element.page_start)
                ),
            )
            for number in range(1, page_count + 1)
        ]
        return ParsedDocument(
            document_id=source.document_id,
            title=source.title or source.file_name,
            file_type=source.file_type.lower().lstrip("."),
            page_count=page_count,
            pages=parsed_pages,
            sections=self._sections(headings, elements, page_count),
            elements=elements,
            metadata=dict(source.metadata),
            parser_info=ParserInfo(
                parser_type=self.parser_type,
                parser_version=self.parser_version,
                parse_quality=1.0 if elements else 0.0,
                warnings=sorted(set(warnings)),
                options={"source": "mineru_json"},
            ),
        )

    def _from_markdown(self, source: ParserInput, markdown: str) -> ParsedDocument:
        elements: list[DocumentElement] = []
        page_elements: dict[int, list[str]] = defaultdict(list)
        headings: list[tuple[str, str, int, int]] = []
        heading_stack: list[str] = []
        current_page = 1
        lines = markdown.splitlines()
        index = 0
        while index < len(lines):
            line = lines[index].strip()
            page_match = re.match(r"^<!--\s*page\s*[:=]\s*(\d+)\s*-->$", line, re.I)
            if page_match:
                current_page = self._page_number(int(page_match.group(1)))
                index += 1
                continue
            if not line:
                index += 1
                continue
            heading_match = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
            if heading_match:
                level = len(heading_match.group(1))
                text = heading_match.group(2)
                element_id = f"p{current_page}-el{len(elements) + 1:04d}"
                heading_stack = heading_stack[: level - 1]
                heading_stack.append(text)
                headings.append((element_id, text, level, current_page))
                self._append_element(
                    elements,
                    page_elements,
                    DocumentElement(
                        element_id=element_id,
                        element_type="heading",
                        text=text,
                        page_start=current_page,
                        heading_path=list(heading_stack),
                    ),
                )
                index += 1
                continue
            if line.startswith("|") and "|" in line[1:]:
                table_lines: list[str] = []
                while index < len(lines) and lines[index].strip().startswith("|"):
                    table_lines.append(lines[index].strip())
                    index += 1
                rows = [self._split_table_row(value) for value in table_lines]
                if len(rows) > 1 and all(set(cell) <= {"-", ":", " "} for cell in rows[1]):
                    rows.pop(1)
                element_id = f"p{current_page}-el{len(elements) + 1:04d}"
                self._append_element(
                    elements,
                    page_elements,
                    DocumentElement(
                        element_id=element_id,
                        element_type="table",
                        text="\n".join(" | ".join(row) for row in rows),
                        page_start=current_page,
                        heading_path=list(heading_stack),
                        table_json={"headers": rows[0] if rows else [], "rows": rows[1:]},
                    ),
                )
                continue
            element_type = "list" if re.match(r"^[-*+]\s+", line) else "paragraph"
            paragraph_lines = [line]
            index += 1
            while index < len(lines) and lines[index].strip() and not re.match(
                r"^(#{1,6})\s+|^<!--\s*page|^\|", lines[index].strip(), re.I
            ):
                paragraph_lines.append(lines[index].strip())
                index += 1
            element_id = f"p{current_page}-el{len(elements) + 1:04d}"
            self._append_element(
                elements,
                page_elements,
                DocumentElement(
                    element_id=element_id,
                    element_type=element_type,
                    text=" ".join(paragraph_lines),
                    page_start=current_page,
                    heading_path=list(heading_stack),
                ),
            )

        page_count = max(page_elements, default=1 if markdown else 0)
        parsed_pages = [
            ParsedPage(
                page_number=number,
                element_ids=page_elements.get(number, []),
                text="\n".join(
                    element.text
                    for element in elements
                    if element.page_start <= number <= (element.page_end or element.page_start)
                ),
            )
            for number in range(1, page_count + 1)
        ]
        return ParsedDocument(
            document_id=source.document_id,
            title=source.title or source.file_name,
            file_type=source.file_type.lower().lstrip("."),
            page_count=page_count,
            pages=parsed_pages,
            sections=self._sections(headings, elements, page_count),
            elements=elements,
            metadata=dict(source.metadata),
            parser_info=ParserInfo(
                parser_type=self.parser_type,
                parser_version=self.parser_version,
                parse_quality=1.0 if elements else 0.0,
                warnings=[],
                options={"source": "mineru_markdown"},
            ),
        )

    @staticmethod
    def _append_element(
        elements: list[DocumentElement],
        page_elements: dict[int, list[str]],
        element: DocumentElement,
    ) -> None:
        elements.append(element)
        page_elements[element.page_start].append(element.element_id)

    @staticmethod
    def _page_number(value: Any) -> int:
        number = int(value)
        return number + 1 if number == 0 else max(number, 1)

    @staticmethod
    def _element_type(block_type: str) -> str:
        if block_type in {"title", "heading", "text_title", "section_header"}:
            return "heading"
        if block_type in {"table", "table_body"}:
            return "table"
        if block_type in {"image", "figure", "image_body"}:
            return "figure"
        if block_type in {"image_caption", "caption"}:
            return "caption"
        if block_type in {"interline_equation", "equation", "formula"}:
            return "formula"
        if block_type in {"footnote"}:
            return "footnote"
        if block_type in {"list", "list_item"}:
            return "list"
        return "paragraph"

    @staticmethod
    def _heading_level(block: dict[str, Any]) -> int:
        value = block.get("level") or block.get("heading_level") or 1
        return max(int(value), 1)

    @classmethod
    def _block_text(cls, block: dict[str, Any]) -> str:
        value = block.get("text") or block.get("content")
        if isinstance(value, str):
            return value
        lines = block.get("lines") or []
        text: list[str] = []
        for line in lines:
            if isinstance(line, str):
                text.append(line)
            elif isinstance(line, dict):
                spans = line.get("spans") or line.get("text") or []
                if isinstance(spans, str):
                    text.append(spans)
                else:
                    text.append(
                        "".join(
                            str(span.get("content", span.get("text", ""))) for span in spans
                        )
                    )
        return "\n".join(value for value in text if value)

    @staticmethod
    def _table_json(block: dict[str, Any]) -> dict[str, Any] | None:
        for key in ("table_json", "table_body", "html", "cells"):
            value = block.get(key)
            if isinstance(value, dict):
                return value
            if value is not None:
                return {"raw": value}
        return None

    @staticmethod
    def _confidence(block: dict[str, Any]) -> float | None:
        value = block.get("confidence")
        return float(value) if isinstance(value, (int, float)) and 0 <= value <= 1 else None

    @staticmethod
    def _bbox(value: Any) -> BBox | None:
        if isinstance(value, dict):
            values = [value.get(key) for key in ("x0", "y0", "x1", "y1")]
        elif isinstance(value, (list, tuple)) and len(value) >= 4:
            values = list(value[:4])
        else:
            return None
        if any(item is None for item in values):
            return None
        return BBox(
            x0=float(values[0]),
            y0=float(values[1]),
            x1=float(values[2]),
            y1=float(values[3]),
        )

    @staticmethod
    def _split_table_row(line: str) -> list[str]:
        return [cell.strip() for cell in line.strip("|").split("|")]

    @staticmethod
    def _sections(
        headings: list[tuple[str, str, int, int]],
        elements: list[DocumentElement],
        page_count: int,
    ) -> list[ParsedSection]:
        sections: list[ParsedSection] = []
        for index, (element_id, title, level, page_start) in enumerate(headings):
            next_start = headings[index + 1][3] if index + 1 < len(headings) else page_count
            page_end = max(page_start, next_start)
            heading_path = next(
                (item.heading_path for item in elements if item.element_id == element_id),
                [title],
            )
            sections.append(
                ParsedSection(
                    section_id=f"section-{element_id}",
                    title=title,
                    level=level,
                    heading_path=list(heading_path),
                    page_start=page_start,
                    page_end=page_end,
                    element_ids=[
                        item.element_id
                        for item in elements
                        if page_start <= item.page_start <= page_end
                    ],
                )
            )
        return sections
