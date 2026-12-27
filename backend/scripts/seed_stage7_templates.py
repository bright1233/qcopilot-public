"""Create reproducible near-real professional DOCX templates for Stage 7."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1] / "app" / "reporting" / "seed_templates"


def _set_cell_shading(cell, fill: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    shading = OxmlElement("w:shd")
    shading.set(qn("w:fill"), fill)
    properties.append(shading)


def _configure(document: Document, title: str) -> None:
    section = document.sections[0]
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.5)
    normal = document.styles["Normal"]
    normal.font.name = "等线"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "等线")
    normal.font.size = Pt(10.5)
    normal.paragraph_format.space_after = Pt(6)
    style_tokens = (
        ("Title", 20, "1F4E79"),
        ("Heading 1", 15, "1F4E79"),
        ("Heading 2", 12, "2F75B5"),
    )
    for name, size, color in style_tokens:
        style = document.styles[name]
        style.font.name = "等线"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "等线")
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor.from_string(color)
    header = section.header.paragraphs[0]
    header.text = title
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    header.runs[0].font.size = Pt(8)
    header.runs[0].font.color.rgb = RGBColor(100, 120, 140)
    footer = section.footer.paragraphs[0]
    footer.text = "QCopilot · 受控来源报告模板"
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.runs[0].font.size = Pt(8)
    footer.runs[0].font.color.rgb = RGBColor(100, 120, 140)


def _cover(document: Document, title: str) -> None:
    paragraph = document.add_paragraph(style="Title")
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.add_run(title)
    subtitle = document.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.add_run("项目：{{project.name}}\n位置：{{project.location}}\n编制日期：{{report.date}}")
    subtitle.runs[0].font.size = Pt(12)
    document.add_page_break()


def _section(document: Document, heading: str, paragraphs: list[str]) -> None:
    document.add_heading(heading, level=1)
    for text in paragraphs:
        document.add_paragraph(text)


def _summary_table(document: Document, headers: list[str], placeholder: str) -> None:
    table = document.add_table(rows=2, cols=len(headers))
    table.style = "Light Shading Accent 1"
    for index, header in enumerate(headers):
        table.cell(0, index).text = header
        _set_cell_shading(table.cell(0, index), "D9EAF7")
    table.cell(1, 0).text = placeholder
    for index in range(1, len(headers)):
        # Materialized ReportTable rows replace the seed body during compile;
        # the remaining cells are deliberately static filler, never fake data.
        table.cell(1, index).text = "—"


def slope_stability() -> None:
    document = Document()
    _configure(document, "边坡稳定性分析报告模板")
    _cover(document, "边坡稳定性分析报告")
    _section(
        document,
        "1 项目概况",
        ["项目名称：{{project.name}}", "项目位置：{{project.location}}", "坐标系：{{project.crs}}"],
    )
    _section(
        document,
        "2 地质背景",
        ["{{rag.geology_summary}}", "证据引用：{{rag.citation.geology}}"],
    )
    document.add_heading("3 监测分析", level=1)
    document.add_paragraph("监测点数量：{{data.query.monitoring_count}}")
    _summary_table(document, ["监测指标", "最新值", "单位"], "{{table.monitoring_summary}}")
    document.add_heading("4 GIS 分析", level=1)
    document.add_paragraph("坡度与风险分区图：{{figure.slope_map}}")
    document.add_paragraph("风险区分析结果：{{workflow.artifact.risk_zone}}")
    _section(document, "5 综合评价", ["{{section.assessment.content}}"])
    _section(document, "6 结论与建议", ["{{section.conclusion.content}}"])
    _section(document, "7 摘要", ["{{section.abstract.content}}"])
    document.save(ROOT / "slope_stability_v1.docx")


def hidden_hazard() -> None:
    document = Document()
    _configure(document, "隐蔽致灾因素普查报告模板")
    _cover(document, "隐蔽致灾因素普查报告")
    _section(
        document,
        "1 项目概况",
        ["项目名称：{{project.name}}", "行政区划：{{project.location}}"],
    )
    _section(
        document,
        "2 普查范围与方法",
        ["{{section.survey.content}}", "依据：{{rag.citation.method}}"],
    )
    document.add_heading("3 致灾因素清单", level=1)
    _summary_table(document, ["因素类型", "位置", "风险等级"], "{{table.hazard_inventory}}")
    _section(
        document,
        "4 风险分析",
        ["{{section.assessment.content}}", "空间成果：{{figure.hazard_map}}"],
    )
    _section(document, "5 结论与建议", ["{{section.conclusion.content}}"])
    document.save(ROOT / "hidden_hazard_survey_v1.docx")


def project_summary() -> None:
    document = Document()
    _configure(document, "综合项目技术报告模板")
    _cover(document, "综合项目技术报告")
    _section(
        document,
        "1 项目概况",
        [
            "{{project.name}}",
            "{{project.description}}",
            "项目面积：{{project.area_km2}} km²",
        ],
    )
    document.add_heading("2 数据汇总", level=1)
    document.add_paragraph("数据版本：{{project.source_matrix_version}}")
    _summary_table(document, ["数据类别", "记录数", "来源"], "{{table.data_summary}}")
    _section(
        document,
        "3 技术分析",
        ["{{section.analysis.content}}", "分析图件：{{figure.analysis_map}}"],
    )
    _section(document, "4 结论与建议", ["{{section.conclusion.content}}"])
    document.save(ROOT / "project_summary_v1.docx")


def main() -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    slope_stability()
    hidden_hazard()
    project_summary()
    print(f"seeded {len(list(ROOT.glob('*.docx')))} templates in {ROOT}")


if __name__ == "__main__":
    main()
