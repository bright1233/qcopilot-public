from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from app.rag.parsers.base import BaseDocumentParser, ParserInput
from app.rag.schemas import ParsedDocument


class ParserAnalysis(BaseModel):
    file_type: str
    page_count: int = Field(default=0, ge=0)
    has_text_layer: bool = False
    scan_ratio: float = Field(default=0, ge=0, le=1)
    layout_complexity: float = Field(default=0, ge=0, le=1)
    table_density: float = Field(default=0, ge=0, le=1)
    figure_density: float = Field(default=0, ge=0, le=1)
    ocr_required: bool = False


class ParserDecision(BaseModel):
    primary_parser: str
    fallback_order: list[str]
    reason: str
    analysis: ParserAnalysis


class ParserRoutingError(RuntimeError):
    pass


@dataclass(frozen=True)
class ParserExecution:
    document: ParsedDocument
    decision: ParserDecision
    parser_used: str


class ParserRouter:
    """Select parsers from document signals and execute safe fallbacks."""

    def __init__(
        self,
        parsers: list[BaseDocumentParser],
        *,
        min_quality: float = 0.35,
    ) -> None:
        self._parsers = {parser.parser_type: parser for parser in parsers}
        self._min_quality = min_quality

    def analyze(self, source: ParserInput) -> ParserAnalysis:
        file_type = source.file_type.lower().lstrip(".")
        if file_type != "pdf":
            return ParserAnalysis(
                file_type=file_type,
                has_text_layer=True,
            )
        try:
            import fitz
        except ImportError:
            return ParserAnalysis(file_type=file_type, ocr_required=True)

        try:
            with fitz.open(stream=source.content, filetype="pdf") as pdf:
                page_count = pdf.page_count
                text_pages = 0
                table_like_pages = 0
                figure_pages = 0
                complex_pages = 0
                for page_index in range(page_count):
                    page = pdf.load_page(page_index)
                    text = page.get_text("text") or ""
                    if text.strip():
                        text_pages += 1
                    blocks = page.get_text("dict").get("blocks", [])
                    if sum(1 for block in blocks if block.get("type") == 0) >= 10:
                        complex_pages += 1
                    if sum(1 for block in blocks if block.get("type") == 1):
                        figure_pages += 1
                    if self._looks_like_table(blocks):
                        table_like_pages += 1
        except Exception:  # noqa: BLE001 - inspect failure is a routing signal
            return ParserAnalysis(file_type=file_type, ocr_required=True)
        scan_ratio = 1 - (text_pages / page_count) if page_count else 1
        return ParserAnalysis(
            file_type=file_type,
            page_count=page_count,
            has_text_layer=text_pages > 0,
            scan_ratio=scan_ratio,
            layout_complexity=complex_pages / page_count if page_count else 1,
            table_density=table_like_pages / page_count if page_count else 0,
            figure_density=figure_pages / page_count if page_count else 0,
            ocr_required=scan_ratio >= 0.5,
        )

    def decide(self, source: ParserInput) -> ParserDecision:
        analysis = self.analyze(source)
        file_type = analysis.file_type
        if file_type != "pdf":
            primary = "docling"
            reason = "structured office/web format"
        elif (
            analysis.ocr_required
            or analysis.table_density >= 0.4
            or analysis.layout_complexity >= 0.5
        ):
            primary = "mineru"
            reason = "scan, table-dense, or layout-complex PDF"
        else:
            primary = "docling"
            reason = "born-digital PDF with a reliable text layer"
        candidates = [primary, "docling" if primary != "docling" else "mineru", "pymupdf"]
        fallback_order = [name for name in candidates if name in self._parsers]
        if not fallback_order:
            raise ParserRoutingError(f"no parser is registered for {file_type}")
        return ParserDecision(
            primary_parser=fallback_order[0],
            fallback_order=fallback_order,
            reason=reason,
            analysis=analysis,
        )

    def parse(self, source: ParserInput) -> ParserExecution:
        decision = self.decide(source)
        errors: list[str] = []
        for fallback_count, parser_name in enumerate(decision.fallback_order):
            parser = self._parsers[parser_name]
            if not parser.can_parse(source):
                errors.append(f"{parser_name}: unsupported file type")
                continue
            try:
                document = parser.parse(source)
            except Exception as exc:  # noqa: BLE001 - fallback boundary
                errors.append(f"{parser_name}: {type(exc).__name__}: {exc}")
                continue
            quality = document.parser_info.parse_quality
            if (
                quality is not None
                and quality < self._min_quality
                and fallback_count < len(decision.fallback_order) - 1
            ):
                errors.append(f"{parser_name}: quality={quality:.3f} below threshold")
                continue
            document.parser_info.fallback_count = fallback_count
            document.parser_info.warnings = sorted(
                set([*document.parser_info.warnings, *errors])
            )
            return ParserExecution(document=document, decision=decision, parser_used=parser_name)
        raise ParserRoutingError("all parsers failed: " + "; ".join(errors))

    @staticmethod
    def _looks_like_table(blocks: list[dict[str, Any]]) -> bool:
        text_blocks = [block for block in blocks if block.get("type") == 0]
        if len(text_blocks) < 4:
            return False
        rows = [block.get("bbox", [0, 0, 0, 0])[1] for block in text_blocks]
        return len(set(round(float(row), 1) for row in rows)) <= max(3, len(rows) // 2)
