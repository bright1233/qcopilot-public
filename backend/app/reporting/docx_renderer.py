"""DOCX renderer for ReportContent IR and approved source artifacts."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

from pydantic import Field

from app.reporting.assembler import ReportDocumentIR
from app.reporting.domain import DomainModel, ReportTable
from app.reporting.placeholders import placeholder_lexer
from app.reporting.registries import RegisteredArtifact
from app.reporting.template_compiler import TemplateCompiler


class DocxRenderResult(DomainModel):
    status: str
    document_path: str | None = None
    paragraph_count: int = 0
    figure_count: int = 0
    table_count: int = 0
    unresolved_placeholders: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class DocxRenderer:
    """Render controlled IR into a copy of an approved DOCX template."""

    _STYLE_BY_ROLE = {
        "report_title": "Title",
        "subtitle": "Subtitle",
        "h1": "Heading 1",
        "h2": "Heading 2",
        "h3": "Heading 3",
        "body": "Normal",
        "caption": "Caption",
        "note": "Quote",
        "table_header": "Normal",
    }

    def render(
        self,
        template_path: str | Path,
        document: ReportDocumentIR,
        output_path: str | Path,
        *,
        bindings: Mapping[str, Any] | None = None,
        figures: Mapping[str, RegisteredArtifact] | None = None,
        tables: Mapping[str, ReportTable] | None = None,
        allow_unresolved_placeholders: bool = False,
        compile_template_body: bool = False,
        consumed_placeholders: Collection[str] | None = None,
    ) -> DocxRenderResult:
        template = Path(template_path)
        output = Path(output_path)
        errors: list[str] = []
        if template.suffix.lower() != ".docx":
            return DocxRenderResult(status="failed", errors=["DOCX template is required"])
        if not template.is_file():
            return DocxRenderResult(
                status="failed", errors=[f"template does not exist: {template}"]
            )
        if output.suffix.lower() != ".docx":
            return DocxRenderResult(status="failed", errors=["DOCX output path is required"])
        try:
            from docx import Document

            doc = Document(str(template))
            self._replace_placeholders(doc, bindings or {})
            ignored_placeholders = set(consumed_placeholders or ())
            unresolved_before_compile = self._unresolved_placeholders(doc, ignored_placeholders)
            if compile_template_body:
                compile_result = TemplateCompiler().compile_document(doc)
                if compile_result.status != "compiled":
                    errors.append(compile_result.error or "template compile failed")
            figure_count, table_count = self._append_blocks(
                doc,
                document.blocks,
                figures or {},
                tables or {},
                errors,
            )
            unresolved = sorted(
                set(unresolved_before_compile)
                | set(self._unresolved_placeholders(doc, ignored_placeholders))
            )
            if unresolved and not allow_unresolved_placeholders:
                errors.extend(f"unresolved placeholder: {item}" for item in unresolved)
            if errors:
                return DocxRenderResult(
                    status="failed",
                    figure_count=figure_count,
                    table_count=table_count,
                    unresolved_placeholders=unresolved,
                    errors=errors,
                )
            output.parent.mkdir(parents=True, exist_ok=True)
            doc.save(str(output))
            return DocxRenderResult(
                status="success",
                document_path=str(output),
                paragraph_count=len(doc.paragraphs),
                figure_count=figure_count,
                table_count=table_count,
                unresolved_placeholders=unresolved,
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors.append(f"DOCX rendering failed: {exc}")
            return DocxRenderResult(status="failed", errors=errors)

    def _append_blocks(
        self,
        doc: Any,
        blocks: list[Any],
        figures: Mapping[str, RegisteredArtifact],
        tables: Mapping[str, ReportTable],
        errors: list[str],
    ) -> tuple[int, int]:
        figure_count = 0
        table_count = 0
        for block in blocks:
            try:
                if block.block_type == "page_break":
                    doc.add_page_break()
                elif block.block_type == "heading":
                    level = self._heading_level(block.style_role)
                    doc.add_heading(block.text, level=level)
                elif block.block_type in {"paragraph", "quote", "note", "caption"}:
                    paragraph = doc.add_paragraph(
                        block.text,
                        style=self._style_name(block.style_role, block.block_type),
                    )
                    if block.block_type == "quote":
                        paragraph.paragraph_format.left_indent = self._twips(360)
                elif block.block_type in {"bullet_list", "numbered_list"}:
                    style = "List Bullet" if block.block_type == "bullet_list" else "List Number"
                    for item in block.items:
                        doc.add_paragraph(item, style=style)
                elif block.block_type == "figure_ref":
                    artifact = figures.get(block.ref_key or "")
                    if artifact is None or not artifact.managed_path:
                        errors.append(f"figure artifact is missing: {block.ref_key}")
                        continue
                    path = Path(artifact.managed_path)
                    if not path.is_file():
                        errors.append(f"figure artifact file is missing: {artifact.artifact_id}")
                        continue
                    inline_shape = doc.add_picture(
                        str(path),
                        width=self._available_picture_width(doc),
                    )
                    self._set_image_metadata(inline_shape, artifact, block)
                    if block.text:
                        doc.add_paragraph(block.text, style="Caption")
                    figure_count += 1
                elif block.block_type == "table_ref":
                    table = tables.get(block.ref_key or "")
                    if table is None:
                        errors.append(f"report table is missing: {block.ref_key}")
                        continue
                    self._append_table(doc, table)
                    if block.text:
                        doc.add_paragraph(block.text, style="Caption")
                    table_count += 1
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors.append(f"block {block.block_type} failed: {exc}")
        return figure_count, table_count

    @staticmethod
    def _available_picture_width(doc: Any) -> Any:
        """Keep generated figures inside the approved template text area."""

        from docx.shared import Inches

        sections = getattr(doc, "sections", None) or []
        if sections:
            section = sections[0]
            width = section.page_width - section.left_margin - section.right_margin
            if width > 0:
                return width
        return Inches(6.3)

    @staticmethod
    def _append_table(doc: Any, table: ReportTable) -> None:
        columns = [str(column.get("name") or column.get("key") or "") for column in table.columns]
        if not columns:
            raise ValueError(f"table has no columns: {table.table_key}")
        if any(any(column not in row for column in columns) for row in table.rows):
            raise ValueError(f"table contains a row without a declared column: {table.table_key}")
        word_table = doc.add_table(rows=1, cols=len(columns))
        word_table.autofit = False
        try:
            word_table.style = "Table Grid"
        except KeyError:
            pass
        for index, column in enumerate(columns):
            word_table.rows[0].cells[index].text = column
        DocxRenderer._mark_table_header(word_table.rows[0])
        for row in table.rows:
            cells = word_table.add_row().cells
            for index, column in enumerate(columns):
                cells[index].text = str(row[column])

    @staticmethod
    def _set_image_metadata(inline_shape: Any, artifact: RegisteredArtifact, block: Any) -> None:
        alt_text = str(
            block.metadata.get("alt_text")
            or artifact.metadata.get("alt_text")
            or artifact.provenance.get("alt_text")
            or f"{artifact.artifact_type} {artifact.artifact_id}"
        ).strip()
        if not alt_text:
            raise ValueError(f"figure alt text is missing: {artifact.artifact_id}")
        doc_pr = inline_shape._inline.docPr
        doc_pr.set("descr", alt_text)
        doc_pr.set("title", alt_text)

    @staticmethod
    def _mark_table_header(row: Any) -> None:
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn

        tr_pr = row._tr.get_or_add_trPr()
        if tr_pr.find(qn("w:tblHeader")) is None:
            header = OxmlElement("w:tblHeader")
            header.set(qn("w:val"), "true")
            tr_pr.append(header)

    def _replace_placeholders(self, doc: Any, bindings: Mapping[str, Any]) -> None:
        for paragraph in self._all_paragraphs(doc):
            text = placeholder_lexer.replace(paragraph.text, bindings)
            if text != paragraph.text:
                paragraph.text = text

    def _unresolved_placeholders(
        self, doc: Any, ignored_keys: Collection[str] = ()
    ) -> list[str]:
        ignored = set(ignored_keys)
        found: list[str] = []
        for paragraph in self._all_paragraphs(doc):
            found.extend(
                token.raw
                for token in placeholder_lexer.scan(paragraph.text)
                if token.key not in ignored
            )
        return sorted(set(found))

    @staticmethod
    def _all_paragraphs(doc: Any):
        yield from doc.paragraphs
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    yield from cell.paragraphs
        for section in doc.sections:
            yield from section.header.paragraphs
            yield from section.footer.paragraphs

    def _style_name(self, style_role: str | None, block_type: str) -> str:
        role = style_role or ("caption" if block_type == "caption" else "body")
        return self._STYLE_BY_ROLE.get(role, "Normal")

    def _heading_level(self, style_role: str | None) -> int:
        return {"h1": 1, "h2": 2, "h3": 3}.get(style_role or "h1", 1)

    @staticmethod
    def _twips(value: int):
        from docx.shared import Twips

        return Twips(value)
