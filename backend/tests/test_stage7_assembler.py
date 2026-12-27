from __future__ import annotations

from app.reporting.assembler import ReportAssembler
from app.reporting.domain import ReportTemplateDefinition, SourceRef
from app.reporting.planner import ReportPlan, ReportSectionPlan
from app.reporting.section_generator import ContentBlock, ReportContentIR


def _plan() -> ReportPlan:
    return ReportPlan(
        report_type="project_summary",
        template_id="template-1",
        template_version=1,
        title="北区项目报告",
        sections=[
            ReportSectionPlan(
                section_key="overview",
                title="项目概况",
                level=1,
                order_index=0,
                generation_mode="generated",
            ),
            ReportSectionPlan(
                section_key="analysis",
                title="分析",
                level=2,
                order_index=1,
                generation_mode="generated",
                depends_on=["overview"],
            ),
            ReportSectionPlan(
                section_key="conclusion",
                title="结论",
                level=1,
                order_index=2,
                generation_mode="generated",
                depends_on=["analysis"],
            ),
        ],
        generation_order=["overview", "analysis", "conclusion"],
    )


def test_report_assembler_is_deterministic_and_assigns_template_driven_numbers() -> None:
    source = SourceRef(source_type="data_query", source_id="result-1")
    sections = {
        "overview": ReportContentIR(
            section_key="overview",
            title="项目概况",
            blocks=[
                ContentBlock(block_type="heading", text="项目概况"),
                ContentBlock(block_type="paragraph", text="项目事实", source_refs=[source]),
                ContentBlock(
                    block_type="figure_ref",
                    ref_key="slope-map",
                    text="边坡图",
                    source_refs=[source],
                ),
            ],
        ),
        "analysis": ReportContentIR(
            section_key="analysis",
            title="分析",
            blocks=[
                ContentBlock(block_type="heading", text="分析"),
                ContentBlock(
                    block_type="table_ref",
                    ref_key="risk-table",
                    text="风险表",
                    source_refs=[source],
                ),
            ],
        ),
        "conclusion": ReportContentIR(
            section_key="conclusion",
            title="结论",
            blocks=[ContentBlock(block_type="heading", text="结论")],
        ),
    }
    template = ReportTemplateDefinition(
        template_id="template-1",
        version=1,
        report_type="project_summary",
        fixed_paragraphs=[{"text": "本报告为受控来源生成。", "style_role": "note"}],
    )
    assembler = ReportAssembler()

    first = assembler.assemble(_plan(), sections, template=template)
    second = assembler.assemble(_plan(), sections, template=template)

    assert first.status == "assembled"
    assert first.document is not None
    assert first.document.cross_references.sections == {
        "overview": "1",
        "analysis": "1.1",
        "conclusion": "2",
    }
    assert first.document.cross_references.figures["slope-map"] == "图1-1"
    assert first.document.cross_references.tables["risk-table"] == "表1.1-1"
    assert first.model_dump(mode="json") == second.model_dump(mode="json")


def test_report_assembler_stops_when_section_content_is_missing() -> None:
    result = ReportAssembler().assemble(_plan(), {})

    assert result.status == "missing"
    assert result.missing_sections == ["overview", "analysis", "conclusion"]


def test_report_assembler_adds_one_source_bound_cover() -> None:
    source = SourceRef(source_type="project_metadata", source_id="project-1")
    template = ReportTemplateDefinition(
        template_id="template-1",
        version=1,
        report_type="project_summary",
        title_schema={"title": "综合项目技术报告"},
        fixed_paragraphs=[
            {"text": "综合项目技术报告"},
            {"text": "模板固定说明", "style_role": "note"},
        ],
    )
    sections = {
        section.section_key: ReportContentIR(
            section_key=section.section_key,
            title=section.title,
            blocks=[ContentBlock(block_type="paragraph", text="受控事实")],
        )
        for section in _plan().sections
    }

    result = ReportAssembler().assemble(
        _plan(),
        sections,
        template=template,
        cover_bindings={
            "project.name": "北区项目",
            "project.location": "北区",
            "report.date": "2026-08-17",
        },
        cover_source_refs=[source],
    )

    assert result.document is not None
    paragraphs = [block.text for block in result.document.blocks if block.block_type == "paragraph"]
    assert paragraphs[0] == "北区项目报告"
    assert "项目：北区项目\n位置：北区\n编制日期：2026-08-17" in paragraphs
    assert paragraphs.count("综合项目技术报告") == 0
    assert "模板固定说明" in paragraphs
    assert result.document.blocks[2].block_type == "page_break"
    assert result.document.blocks[0].source_refs == [source]
