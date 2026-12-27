from __future__ import annotations

from collections import defaultdict
from io import BytesIO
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

_LABEL_MAP = {
    "title": "heading",
    "section_header": "heading",
    "heading": "heading",
    "text": "paragraph",
    "paragraph": "paragraph",
    "list_item": "list",
    "list": "list",
    "table": "table",
    "picture": "figure",
    "figure": "figure",
    "caption": "caption",
    "formula": "formula",
    "footnote": "footnote",
    "page_header": "header",
    "header": "header",
    "page_footer": "footer",
    "footer": "footer",
    "page_number": "page_number",
}


class DoclingParser(BaseDocumentParser):
    """Convert Docling's document model into the QCopilot IR.

    Docling is imported lazily because the optional runtime is heavyweight. A
    converter can be injected in tests or by an application-specific runtime.
    """

    parser_type = "docling"
    parser_version = "v1"
    supported_file_types = frozenset({"pdf", "docx", "pptx", "html", "htm", "md", "markdown"})

    def __init__(self, converter: Any | None = None) -> None:
        self._converter = converter

    def parse(self, source: ParserInput) -> ParsedDocument:
        converter = self._converter or self._build_converter()
        result = converter.convert(self._source_stream(source))
        document = getattr(result, "document", result)
        return self._to_ir(source, document)

    @staticmethod
    def _build_converter() -> Any:
        try:
            from docling.document_converter import DocumentConverter
        except ImportError as exc:  # pragma: no cover - exercised in deployment
            raise RuntimeError("Docling is not installed; configure a parser fallback") from exc
        return DocumentConverter()

    @staticmethod
    def _source_stream(source: ParserInput) -> Any:
        try:
            from docling.datamodel.base_models import DocumentStream
        except ImportError:
            return BytesIO(source.content)
        return DocumentStream(name=source.file_name, stream=BytesIO(source.content))

    def _to_ir(self, source: ParserInput, document: Any) -> ParsedDocument:
        elements: list[DocumentElement] = []
        page_elements: dict[int, list[str]] = defaultdict(list)
        heading_stack: list[str] = []
        heading_ids: list[tuple[str, str, int, int]] = []
        warnings: list[str] = []

        iterator = getattr(document, "iterate_items", None)
        if callable(iterator):
            items = iterator()
        else:
            items = self._fallback_items(document)

        for index, item_record in enumerate(items, start=1):
            item, level = self._unpack_item(item_record)
            label = self._label(item)
            element_type = _LABEL_MAP.get(label, "paragraph")
            text = self._text(item)
            page_start, page_end = self._page_range(item)
            if page_start is None:
                page_start = 1
                warnings.append(f"element_{index} missing page provenance; assigned page 1")
            if page_end is None:
                page_end = page_start

            element_id = self._element_id(item, index)
            if element_type == "heading":
                level = max(level or self._item_level(item) or 1, 1)
                heading_stack = heading_stack[: level - 1]
                heading_stack.append(text)
                heading_ids.append((element_id, text, level, page_start))

            element = DocumentElement(
                element_id=element_id,
                element_type=element_type,
                text=text,
                page_start=page_start,
                page_end=page_end,
                bbox=self._bbox(item),
                heading_path=list(heading_stack),
                table_json=self._table_json(item) if element_type == "table" else None,
                figure_ref=self._figure_ref(item) if element_type == "figure" else None,
                confidence=self._confidence(item),
            )
            elements.append(element)
            for page_number in range(page_start, page_end + 1):
                page_elements[page_number].append(element_id)

        page_count = self._page_count(document, page_elements, source)
        pages = [
            ParsedPage(
                page_number=page_number,
                element_ids=page_elements.get(page_number, []),
                text="\n".join(
                    element.text
                    for element in elements
                    if element.page_start <= page_number <= (element.page_end or element.page_start)
                ),
            )
            for page_number in range(1, page_count + 1)
        ]
        sections = self._sections(heading_ids, elements, page_count)
        return ParsedDocument(
            document_id=source.document_id,
            title=source.title or source.file_name,
            file_type=source.file_type.lower().lstrip("."),
            page_count=page_count,
            pages=pages,
            sections=sections,
            elements=elements,
            metadata=dict(source.metadata),
            parser_info=ParserInfo(
                parser_type=self.parser_type,
                parser_version=self.parser_version,
                parse_quality=self._quality(page_count, elements),
                warnings=sorted(set(warnings)),
            ),
        )

    @staticmethod
    def _unpack_item(record: Any) -> tuple[Any, int | None]:
        if isinstance(record, tuple):
            return record[0], record[1] if len(record) > 1 and isinstance(record[1], int) else None
        return record, None

    @staticmethod
    def _label(item: Any) -> str:
        label = getattr(item, "label", "paragraph")
        return str(getattr(label, "value", label)).lower()

    @staticmethod
    def _text(item: Any) -> str:
        value = getattr(item, "text", None)
        if value is not None:
            return str(value)
        export = getattr(item, "export_to_text", None)
        if callable(export):
            return str(export())
        return ""

    @staticmethod
    def _element_id(item: Any, index: int) -> str:
        value = getattr(item, "self_ref", None) or getattr(item, "element_id", None)
        return str(value) if value else f"el-{index:06d}"

    @staticmethod
    def _item_level(item: Any) -> int | None:
        value = getattr(item, "level", None)
        return value if isinstance(value, int) else None

    @staticmethod
    def _provenance(item: Any) -> list[Any]:
        provenance = getattr(item, "prov", None) or getattr(item, "provenance", None) or []
        return list(provenance)

    @classmethod
    def _page_range(cls, item: Any) -> tuple[int | None, int | None]:
        pages = [getattr(prov, "page_no", None) for prov in cls._provenance(item)]
        pages = [page for page in pages if isinstance(page, int) and page >= 1]
        return (min(pages), max(pages)) if pages else (None, None)

    @classmethod
    def _bbox(cls, item: Any) -> BBox | None:
        provenance = cls._provenance(item)
        raw = getattr(provenance[0], "bbox", None) if provenance else None
        if raw is None:
            return None
        values = [getattr(raw, key, None) for key in ("l", "t", "r", "b")]
        if any(value is None for value in values):
            values = [getattr(raw, key, None) for key in ("x0", "y0", "x1", "y1")]
        if any(value is None for value in values):
            return None
        return BBox(
            x0=float(values[0]),
            y0=float(values[1]),
            x1=float(values[2]),
            y1=float(values[3]),
        )

    @staticmethod
    def _confidence(item: Any) -> float | None:
        value = getattr(item, "confidence", None)
        return float(value) if isinstance(value, (int, float)) and 0 <= value <= 1 else None

    @staticmethod
    def _table_json(item: Any) -> dict[str, Any] | None:
        for name in ("data", "table_json", "export_to_dict"):
            value = getattr(item, name, None)
            if callable(value):
                value = value()
            if isinstance(value, dict):
                return value
        return None

    @staticmethod
    def _figure_ref(item: Any) -> str | None:
        value = getattr(item, "self_ref", None) or getattr(item, "figure_ref", None)
        return str(value) if value else None

    @staticmethod
    def _page_count(document: Any, page_elements: dict[int, list[str]], source: ParserInput) -> int:
        pages = getattr(document, "pages", None)
        if isinstance(pages, dict):
            numbers = [key for key in pages if isinstance(key, int) and key >= 1]
            if numbers:
                return max(numbers)
        if hasattr(pages, "__len__") and pages:
            return len(pages)
        if page_elements:
            return max(page_elements)
        return 1 if source.content else 0

    @staticmethod
    def _quality(page_count: int, elements: list[DocumentElement]) -> float:
        if not page_count and not elements:
            return 0.0
        if not elements:
            return 0.5
        return 1.0

    @staticmethod
    def _sections(
        headings: list[tuple[str, str, int, int]],
        elements: list[DocumentElement],
        page_count: int,
    ) -> list[ParsedSection]:
        sections: list[ParsedSection] = []
        for index, (element_id, title, level, page_start) in enumerate(headings):
            next_page = headings[index + 1][3] - 1 if index + 1 < len(headings) else page_count
            page_end = max(page_start, next_page)
            heading_path = next(
                (element.heading_path for element in elements if element.element_id == element_id),
                [title],
            )
            element_ids = [
                element.element_id
                for element in elements
                if element.page_start >= page_start and element.page_start <= page_end
            ]
            sections.append(
                ParsedSection(
                    section_id=f"section-{element_id}",
                    title=title,
                    level=level,
                    heading_path=list(heading_path),
                    page_start=page_start,
                    page_end=page_end,
                    element_ids=element_ids,
                )
            )
        return sections

    @staticmethod
    def _fallback_items(document: Any) -> list[tuple[Any, int]]:
        items: list[tuple[Any, int]] = []
        for name in ("texts", "tables", "pictures"):
            values = getattr(document, name, None) or []
            items.extend((item, 1) for item in values)
        return items
