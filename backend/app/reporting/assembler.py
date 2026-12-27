"""Deterministic report assembly, numbering, captions and cross-references."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping

from pydantic import Field

from app.reporting.domain import DomainModel, ReportTemplateDefinition, SourceRef
from app.reporting.planner import ReportPlan, ReportSectionPlan
from app.reporting.section_generator import ContentBlock, ReportContentIR


class CrossReferenceRegistry(DomainModel):
    sections: dict[str, str] = Field(default_factory=dict)
    figures: dict[str, str] = Field(default_factory=dict)
    tables: dict[str, str] = Field(default_factory=dict)
    citations: dict[str, str] = Field(default_factory=dict)


class HeadingNumberingEngine:
    """Produce stable decimal section numbers from template section levels."""

    def number(self, sections: list[ReportSectionPlan]) -> dict[str, str]:
        counters = [0] * 9
        result: dict[str, str] = {}
        for section in sections:
            level = max(1, min(section.level, len(counters)))
            counters[level - 1] += 1
            for index in range(level, len(counters)):
                counters[index] = 0
            result[section.section_key] = ".".join(
                str(value) for value in counters[:level] if value
            )
        return result


class CaptionEngine:
    def figure_caption(self, section_number: str, local_number: int, title: str = "") -> str:
        prefix = f"图{section_number}-{local_number}"
        return f"{prefix} {title}".strip()

    def table_caption(self, section_number: str, local_number: int, title: str = "") -> str:
        prefix = f"表{section_number}-{local_number}"
        return f"{prefix} {title}".strip()


class ReportDocumentIR(DomainModel):
    title: str = ""
    blocks: list[ContentBlock] = Field(default_factory=list)
    sections: list[ReportContentIR] = Field(default_factory=list)
    cross_references: CrossReferenceRegistry = Field(default_factory=CrossReferenceRegistry)


class AssemblyResult(DomainModel):
    status: str
    document: ReportDocumentIR | None = None
    missing_sections: list[str] = Field(default_factory=list)
    message: str = ""


class ReportAssembler:
    """Build the final renderer-neutral document without calling an LLM."""

    def __init__(
        self,
        *,
        numbering: HeadingNumberingEngine | None = None,
        captions: CaptionEngine | None = None,
    ) -> None:
        self.numbering = numbering or HeadingNumberingEngine()
        self.captions = captions or CaptionEngine()

    def assemble(
        self,
        plan: ReportPlan,
        sections: dict[str, ReportContentIR],
        *,
        template: ReportTemplateDefinition | None = None,
        cover_bindings: Mapping[str, str] | None = None,
        cover_source_refs: list[SourceRef] | None = None,
    ) -> AssemblyResult:
        ordered_plans = sorted(
            plan.sections,
            key=lambda item: (item.order_index, item.level, item.section_key),
        )
        missing = [item.section_key for item in ordered_plans if item.section_key not in sections]
        if missing:
            return AssemblyResult(
                status="missing",
                missing_sections=missing,
                message="cannot assemble a document with missing section content",
            )
        section_contents = [sections[item.section_key] for item in ordered_plans]
        numbers = self.numbering.number(ordered_plans)
        references = CrossReferenceRegistry(
            sections=numbers,
            figures={},
            tables={},
            citations={},
        )
        document_blocks: list[ContentBlock] = []
        if cover_bindings is not None:
            document_blocks.extend(
                self._cover_blocks(
                    plan,
                    cover_bindings,
                    source_refs=cover_source_refs or [],
                )
            )
        if template is not None:
            document_blocks.extend(self._fixed_blocks(template))
        figure_counts: defaultdict[str, int] = defaultdict(int)
        table_counts: defaultdict[str, int] = defaultdict(int)
        for plan_section, content in zip(ordered_plans, section_contents, strict=True):
            section_number = numbers[plan_section.section_key]
            document_blocks.append(
                ContentBlock(
                    block_type="heading",
                    text=f"{section_number} {content.title}".strip(),
                    style_role=self._heading_role(plan_section.level),
                    metadata={
                        "section_key": plan_section.section_key,
                        "display_number": section_number,
                    },
                )
            )
            for block in content.blocks:
                assembled = block.model_copy(deep=True)
                if assembled.block_type == "heading":
                    continue
                if assembled.block_type == "figure_ref" and assembled.ref_key:
                    figure_counts[plan_section.section_key] += 1
                    display = self.captions.figure_caption(
                        section_number,
                        figure_counts[plan_section.section_key],
                        assembled.text,
                    )
                    references.figures[assembled.ref_key] = display.split(" ", 1)[0]
                    assembled.text = display
                    assembled.metadata = {
                        **assembled.metadata,
                        "display_number": references.figures[assembled.ref_key],
                    }
                elif assembled.block_type == "table_ref" and assembled.ref_key:
                    table_counts[plan_section.section_key] += 1
                    display = self.captions.table_caption(
                        section_number,
                        table_counts[plan_section.section_key],
                        assembled.text,
                    )
                    references.tables[assembled.ref_key] = display.split(" ", 1)[0]
                    assembled.text = display
                    assembled.metadata = {
                        **assembled.metadata,
                        "display_number": references.tables[assembled.ref_key],
                    }
                document_blocks.append(assembled)
        return AssemblyResult(
            status="assembled",
            document=ReportDocumentIR(
                title=plan.title,
                blocks=document_blocks,
                sections=section_contents,
                cross_references=references,
            ),
        )

    @staticmethod
    def _fixed_blocks(template: ReportTemplateDefinition) -> list[ContentBlock]:
        blocks: list[ContentBlock] = []
        template_title = str(template.title_schema.get("title") or "").strip()
        for item in template.fixed_paragraphs:
            text = str(item.get("text") or "").strip()
            # Seed templates use a static cover title.  The assembled cover is
            # the single source of the rendered title, so do not retain the
            # template copy and create a duplicate heading.
            if text and text != template_title:
                blocks.append(
                    ContentBlock(
                        block_type="paragraph",
                        text=text,
                        style_role=str(item.get("style_role") or "body"),
                        metadata={"fixed_template_text": True},
                    )
                )
        return blocks

    @staticmethod
    def _cover_blocks(
        plan: ReportPlan,
        bindings: Mapping[str, str],
        *,
        source_refs: list[SourceRef],
    ) -> list[ContentBlock]:
        """Create a deterministic cover from resolved project metadata.

        Cover values are resolved by ``RenderBindingResolver`` before this
        method is called.  This keeps title/location/date rendering inside the
        controlled-source pipeline instead of copying template text or asking
        a generator to invent metadata.
        """

        project_name = str(bindings.get("project.name") or "").strip()
        location = str(bindings.get("project.location") or "").strip()
        report_date = str(bindings.get("report.date") or "").strip()
        metadata_lines = [
            f"项目：{project_name}" if project_name else "",
            f"位置：{location}" if location else "",
            f"编制日期：{report_date}" if report_date else "",
        ]
        metadata_text = "\n".join(item for item in metadata_lines if item)
        blocks = [
            ContentBlock(
                block_type="paragraph",
                text=plan.title,
                style_role="report_title",
                metadata={"cover": True},
                source_refs=list(source_refs),
            )
        ]
        if metadata_text:
            blocks.append(
                ContentBlock(
                    block_type="paragraph",
                    text=metadata_text,
                    style_role="subtitle",
                    metadata={"cover": True},
                    source_refs=list(source_refs),
                )
            )
        blocks.append(ContentBlock(block_type="page_break", metadata={"cover": True}))
        return blocks

    @staticmethod
    def _heading_role(level: int) -> str:
        return {1: "h1", 2: "h2", 3: "h3"}.get(level, "h3")
