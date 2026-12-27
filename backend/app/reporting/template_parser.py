"""Safe DOCX template inspection for the Stage 7 template engine."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from docx import Document

from app.reporting.domain import (
    FigureSlot,
    ReportTemplateDefinition,
    TableSlot,
    TemplatePlaceholder,
    TemplateSection,
)
from app.reporting.placeholders import placeholder_lexer

_HEADING = re.compile(r"^Heading\s*(\d+)$", re.IGNORECASE)
_NUMBERED_HEADING = re.compile(r"^\s*((?:\d+\.)*\d+)[\s、.]*(.*)$")
_EXTERNAL_SCHEME = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|[/\\]{2}|[a-zA-Z]:[/\\])")


class TemplateSecurityError(ValueError):
    """Raised when a DOCX package violates the template upload policy."""


class TemplateParseError(ValueError):
    """Raised when a safe DOCX cannot be converted to a definition."""


class DocxTemplateParser:
    def __init__(
        self,
        *,
        max_package_bytes: int = 50 * 1024 * 1024,
        max_uncompressed_bytes: int = 200 * 1024 * 1024,
        max_entries: int = 2_000,
        max_compression_ratio: int = 100,
    ) -> None:
        self.max_package_bytes = max_package_bytes
        self.max_uncompressed_bytes = max_uncompressed_bytes
        self.max_entries = max_entries
        self.max_compression_ratio = max_compression_ratio

    def parse_file(
        self,
        path: str | Path,
        *,
        template_id: str,
        version: int,
        report_type: str,
    ) -> ReportTemplateDefinition:
        source = Path(path)
        if source.suffix.lower() != ".docx":
            raise TemplateSecurityError("only .docx templates are accepted")
        try:
            content = source.read_bytes()
        except OSError as exc:
            raise TemplateParseError(f"template cannot be read: {source.name}") from exc
        return self.parse_bytes(
            content,
            template_id=template_id,
            version=version,
            report_type=report_type,
        )

    def parse_bytes(
        self,
        content: bytes,
        *,
        template_id: str,
        version: int,
        report_type: str,
    ) -> ReportTemplateDefinition:
        package = self._open_safe_package(content)
        try:
            document = Document(io.BytesIO(content))
        except Exception as exc:  # python-docx exposes several parser exception types
            raise TemplateParseError("safe DOCX package could not be parsed") from exc

        headings: list[tuple[str, int, int]] = []
        heading_titles: dict[str, str] = {}
        fixed_paragraphs: list[dict[str, Any]] = []
        placeholders: list[TemplatePlaceholder] = []
        figure_slots: dict[str, FigureSlot] = {}
        table_slots: dict[str, TableSlot] = {}

        for index, paragraph in enumerate(document.paragraphs):
            text = paragraph.text.strip()
            level = self._heading_level(paragraph.style.name if paragraph.style else "")
            if level is not None and text:
                section_key = self._section_key(text, len(headings) + 1)
                headings.append((section_key, level, index))
                heading_titles[section_key] = text
            elif text and not placeholder_lexer.contains(text):
                fixed_paragraphs.append({"index": index, "text": text})
            self._collect_placeholders(
                text,
                section_key=self._current_section_key(headings),
                placeholders=placeholders,
                figure_slots=figure_slots,
                table_slots=table_slots,
            )

        for table_index, table in enumerate(document.tables):
            rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            for row_index, row in enumerate(rows):
                for column_index, text in enumerate(row):
                    self._collect_placeholders(
                        text,
                        section_key=self._current_section_key(headings),
                        placeholders=placeholders,
                        figure_slots=figure_slots,
                        table_slots=table_slots,
                        table_context={
                            "table_index": table_index,
                            "row_index": row_index,
                            "column_index": column_index,
                        },
                    )

        header_footer = self._parse_header_footer(document, placeholders, figure_slots, table_slots)
        sections = self._build_sections(
            headings,
            heading_titles,
            placeholders,
            figure_slots,
            table_slots,
        )
        style_schema = self._parse_styles(document)
        section_break_schema = {
            "section_count": len(document.sections),
            "section_breaks": [str(section.start_type) for section in document.sections],
        }
        title = self._title(document, headings)

        # Keep the original package validation visible to callers without
        # retaining raw XML or arbitrary filesystem paths in business state.
        return ReportTemplateDefinition(
            template_id=template_id,
            version=version,
            report_type=report_type,
            title_schema={"title": title, "source_format": "docx"},
            section_schema=sections,
            fixed_paragraphs=fixed_paragraphs,
            style_schema={"styles": style_schema, "package_entries": len(package.namelist())},
            numbering_schema={
                "source": "template",
                "heading_count": len(headings),
                "section_breaks": section_break_schema,
            },
            header_footer_schema=header_footer,
            placeholders=self._unique_placeholders(placeholders),
            figure_slots=list(figure_slots.values()),
            table_slots=list(table_slots.values()),
        )

    def _open_safe_package(self, content: bytes) -> zipfile.ZipFile:
        if len(content) > self.max_package_bytes:
            raise TemplateSecurityError("template package exceeds size limit")
        try:
            package = zipfile.ZipFile(io.BytesIO(content))
        except zipfile.BadZipFile as exc:
            raise TemplateParseError("template is not a valid DOCX package") from exc

        infos = package.infolist()
        if len(infos) > self.max_entries:
            package.close()
            raise TemplateSecurityError("template contains too many package entries")
        total_uncompressed = 0
        for info in infos:
            normalized = info.filename.replace("\\", "/")
            if normalized.startswith("/") or any(part == ".." for part in normalized.split("/")):
                package.close()
                raise TemplateSecurityError("template contains a path traversal entry")
            total_uncompressed += info.file_size
            if total_uncompressed > self.max_uncompressed_bytes:
                package.close()
                raise TemplateSecurityError("template uncompressed size exceeds limit")
            if info.file_size and info.compress_size == 0:
                package.close()
                raise TemplateSecurityError("template contains an invalid compressed entry")
            if (
                info.compress_size
                and info.file_size / info.compress_size > self.max_compression_ratio
            ):
                package.close()
                raise TemplateSecurityError("template compression ratio exceeds zip-bomb limit")

        names = set(package.namelist())
        if "word/document.xml" not in names or "[Content_Types].xml" not in names:
            package.close()
            raise TemplateParseError("template is missing required DOCX parts")
        if any("vbaproject" in name.lower() for name in names):
            package.close()
            raise TemplateSecurityError("macro-enabled templates are not accepted")
        content_types = package.read("[Content_Types].xml").lower()
        if b"vnd.ms-word.vbaProject".lower() in content_types:
            package.close()
            raise TemplateSecurityError("macro-enabled templates are not accepted")
        self._validate_relationships(package)
        return package

    def _validate_relationships(self, package: zipfile.ZipFile) -> None:
        relationship_namespace = "http://schemas.openxmlformats.org/package/2006/relationships"
        for name in package.namelist():
            if not name.endswith(".rels"):
                continue
            try:
                root = ElementTree.fromstring(package.read(name))
            except ElementTree.ParseError as exc:
                package.close()
                raise TemplateSecurityError("template relationship XML is invalid") from exc
            for relationship in root.findall(f"{{{relationship_namespace}}}Relationship"):
                target = relationship.attrib.get("Target", "")
                mode = relationship.attrib.get("TargetMode", "").lower()
                if mode == "external" or _EXTERNAL_SCHEME.match(target):
                    package.close()
                    raise TemplateSecurityError("external template relationships are not allowed")

    @staticmethod
    def _heading_level(style_name: str) -> int | None:
        match = _HEADING.match(style_name.strip())
        return int(match.group(1)) if match else None

    @staticmethod
    def _section_key(text: str, index: int) -> str:
        numbered = _NUMBERED_HEADING.match(text)
        if numbered:
            return numbered.group(1).replace(".", "_")
        words = re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower()
        return words or f"section_{index}"

    @staticmethod
    def _current_section_key(headings: list[tuple[str, int, int]]) -> str | None:
        return headings[-1][0] if headings else None

    def _collect_placeholders(
        self,
        text: str,
        *,
        section_key: str | None,
        placeholders: list[TemplatePlaceholder],
        figure_slots: dict[str, FigureSlot],
        table_slots: dict[str, TableSlot],
        table_context: dict[str, Any] | None = None,
    ) -> None:
        for token in placeholder_lexer.scan(text):
            key = token.key
            placeholder_type = self._placeholder_type(key)
            placeholders.append(
                TemplatePlaceholder(
                    key=key,
                    placeholder_type=placeholder_type,
                    section_key=section_key,
                    instruction="table_cell" if table_context else "",
                )
            )
            if placeholder_type == "figure":
                figure_key = key.split(".", 1)[1]
                figure_slots.setdefault(
                    figure_key,
                    FigureSlot(
                        figure_key=figure_key,
                        section_key=section_key or "unbound",
                        required=True,
                    ),
                )
            if placeholder_type == "table":
                table_key = key.split(".", 1)[1]
                table_slots.setdefault(
                    table_key,
                    TableSlot(
                        table_key=table_key,
                        section_key=section_key or "unbound",
                        required=True,
                    ),
                )

    @staticmethod
    def _placeholder_type(key: str) -> str:
        prefix = key.split(".", 1)[0]
        if prefix == "project":
            return "project_field"
        if prefix == "report" and key == "report.date":
            return "date"
        if prefix == "section":
            return "section_content"
        if prefix in {"data", "query"}:
            return "data_query"
        if prefix in {"rag", "citation", "evidence"}:
            return "rag_evidence"
        if prefix in {"workflow", "artifact"}:
            return "workflow_artifact"
        if prefix == "figure":
            return "figure"
        if prefix == "table":
            return "table"
        if prefix == "manual":
            return "manual"
        return "text"

    @staticmethod
    def _unique_placeholders(values: list[TemplatePlaceholder]) -> list[TemplatePlaceholder]:
        result: dict[tuple[str, str | None], TemplatePlaceholder] = {}
        for value in values:
            result.setdefault((value.key, value.section_key), value)
        return list(result.values())

    @staticmethod
    def _build_sections(
        headings: list[tuple[str, int, int]],
        heading_titles: dict[str, str],
        placeholders: list[TemplatePlaceholder],
        figure_slots: dict[str, FigureSlot],
        table_slots: dict[str, TableSlot],
    ) -> list[TemplateSection]:
        result: list[TemplateSection] = []
        for order, (section_key, level, _) in enumerate(headings, start=1):
            section_placeholders = [
                item for item in placeholders if item.section_key == section_key
            ]
            source_types = {
                item.placeholder_type
                for item in section_placeholders
                if item.placeholder_type
                in {"project_field", "data_query", "rag_evidence", "workflow_artifact"}
            }
            source_map = {
                "project_field": "project_metadata",
                "data_query": "data_query",
                "rag_evidence": "rag_evidence",
                "workflow_artifact": "workflow_artifact",
            }
            result.append(
                TemplateSection(
                    section_key=section_key,
                    title=heading_titles[section_key],
                    level=level,
                    order_index=order,
                    generation_mode="hybrid" if source_types else "generated",
                    required_sources=sorted(source_map[item] for item in source_types),
                    required_artifacts=[
                        key for key, slot in figure_slots.items() if slot.section_key == section_key
                    ],
                    required_tables=[
                        key for key, slot in table_slots.items() if slot.section_key == section_key
                    ],
                )
            )
        return result

    @staticmethod
    def _parse_header_footer(document: Any, *registries: Any) -> dict[str, Any]:
        placeholders, figure_slots, table_slots = registries
        headers: list[str] = []
        footers: list[str] = []
        for section in document.sections:
            for paragraph in section.header.paragraphs:
                if paragraph.text.strip():
                    headers.append(paragraph.text.strip())
                DocxTemplateParser()._collect_placeholders(
                    paragraph.text,
                    section_key=None,
                    placeholders=placeholders,
                    figure_slots=figure_slots,
                    table_slots=table_slots,
                )
            for paragraph in section.footer.paragraphs:
                if paragraph.text.strip():
                    footers.append(paragraph.text.strip())
                DocxTemplateParser()._collect_placeholders(
                    paragraph.text,
                    section_key=None,
                    placeholders=placeholders,
                    figure_slots=figure_slots,
                    table_slots=table_slots,
                )
        return {"headers": headers, "footers": footers}

    @staticmethod
    def _parse_styles(document: Any) -> list[dict[str, Any]]:
        styles: list[dict[str, Any]] = []
        for style in document.styles:
            base_style = getattr(style, "base_style", None)
            styles.append(
                {
                    "name": style.name,
                    "type": str(style.type),
                    "base_style": base_style.name if base_style else None,
                }
            )
        return styles

    @staticmethod
    def _title(document: Any, headings: list[tuple[str, int, int]]) -> str:
        for paragraph in document.paragraphs:
            if (
                paragraph.style
                and paragraph.style.name.lower() == "title"
                and paragraph.text.strip()
            ):
                return paragraph.text.strip()
        return headings[0][0] if headings else ""
