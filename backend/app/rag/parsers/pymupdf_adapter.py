from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from app.rag.parsers.base import BaseDocumentParser, ParserInput
from app.rag.schemas import BBox, DocumentElement, ParsedDocument, ParsedPage, ParserInfo


class PageVerification(BaseModel):
    page_number: int = Field(ge=1)
    verified: bool
    reason: str
    quote: str = ""


class PyMuPDFParser(BaseDocumentParser):
    """Fast PDF text/page-map parser and safe fallback for citation checks."""

    parser_type = "pymupdf"
    parser_version = "v1"
    supported_file_types = frozenset({"pdf"})

    def parse(self, source: ParserInput) -> ParsedDocument:
        try:
            import fitz
        except ImportError as exc:  # pragma: no cover - exercised in deployment
            raise RuntimeError("PyMuPDF is not installed") from exc

        with fitz.open(stream=source.content, filetype="pdf") as pdf:
            elements: list[DocumentElement] = []
            pages: list[ParsedPage] = []
            text_pages = 0
            for page_index in range(pdf.page_count):
                page_number = page_index + 1
                page = pdf.load_page(page_index)
                page_text = page.get_text("text") or ""
                if page_text.strip():
                    text_pages += 1
                page_elements = self._page_elements(page, page_number)
                elements.extend(page_elements)
                pages.append(
                    ParsedPage(
                        page_number=page_number,
                        width=float(page.rect.width),
                        height=float(page.rect.height),
                        element_ids=[element.element_id for element in page_elements],
                        text=page_text,
                    )
                )
            quality = text_pages / pdf.page_count if pdf.page_count else 0.0
            return ParsedDocument(
                document_id=source.document_id,
                title=source.title or source.file_name,
                file_type="pdf",
                page_count=pdf.page_count,
                pages=pages,
                sections=[],
                elements=elements,
                metadata=dict(source.metadata),
                parser_info=ParserInfo(
                    parser_type=self.parser_type,
                    parser_version=self.parser_version,
                    parse_quality=quality,
                    warnings=(
                        []
                        if quality == 1
                        else ["one or more pages have no reliable text layer"]
                    ),
                    options={"text_pages": text_pages},
                ),
            )

    @staticmethod
    def _page_elements(page: Any, page_number: int) -> list[DocumentElement]:
        blocks = page.get_text("dict").get("blocks", [])
        elements: list[DocumentElement] = []
        for block_index, block in enumerate(blocks, start=1):
            bbox = block.get("bbox")
            block_type = block.get("type", 0)
            text = PyMuPDFParser._block_text(block)
            if block_type == 1:
                element_type = "figure"
                text = text or ""
            elif not text.strip():
                continue
            else:
                element_type = "paragraph"
            elements.append(
                DocumentElement(
                    element_id=f"p{page_number}-el{block_index:04d}",
                    element_type=element_type,
                    text=text,
                    page_start=page_number,
                    page_end=page_number,
                    bbox=PyMuPDFParser._bbox(bbox),
                    figure_ref=f"pdf-page-{page_number}-image-{block_index}"
                    if element_type == "figure"
                    else None,
                )
            )
        return elements

    @staticmethod
    def _block_text(block: dict[str, Any]) -> str:
        lines = block.get("lines") or []
        values: list[str] = []
        for line in lines:
            spans = line.get("spans") or []
            values.append("".join(str(span.get("text", "")) for span in spans))
        return "\n".join(value for value in values if value)

    @staticmethod
    def _bbox(value: Any) -> BBox | None:
        if not isinstance(value, (list, tuple)) or len(value) < 4:
            return None
        return BBox(x0=float(value[0]), y0=float(value[1]), x1=float(value[2]), y1=float(value[3]))

    @staticmethod
    def verify_page(source: ParserInput, page_number: int, quote: str = "") -> PageVerification:
        try:
            import fitz
        except ImportError:
            return PageVerification(
                page_number=page_number,
                verified=False,
                reason="pymupdf_unavailable",
                quote=quote,
            )
        if page_number < 1:
            return PageVerification(
                page_number=1,
                verified=False,
                reason="page_out_of_range",
                quote=quote,
            )
        with fitz.open(stream=source.content, filetype="pdf") as pdf:
            if page_number > pdf.page_count:
                return PageVerification(
                    page_number=page_number,
                    verified=False,
                    reason="page_out_of_range",
                    quote=quote,
                )
            page_text = pdf.load_page(page_number - 1).get_text("text") or ""
        if not quote.strip():
            return PageVerification(
                page_number=page_number,
                verified=bool(page_text.strip()),
                reason="page_text_present" if page_text.strip() else "page_text_empty",
                quote=quote,
            )
        normalized_text = _normalize_for_match(page_text)
        normalized_quote = _normalize_for_match(quote)
        verified = normalized_quote in normalized_text
        if not verified:
            tokens = [token for token in normalized_quote.split(" ") if token]
            verified = len(tokens) >= 3 and all(token in normalized_text for token in tokens)
        return PageVerification(
            page_number=page_number,
            verified=verified,
            reason="quote_found" if verified else "quote_not_found",
            quote=quote,
        )


def _normalize_for_match(value: str) -> str:
    return re.sub(r"\s+", " ", value.replace("\u00a0", " ")).strip()
