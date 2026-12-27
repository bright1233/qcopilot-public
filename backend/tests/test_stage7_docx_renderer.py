from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from PIL import Image

from app.reporting.assembler import CrossReferenceRegistry, ReportDocumentIR
from app.reporting.docx_renderer import DocxRenderer
from app.reporting.domain import ReportTable, SourceRef
from app.reporting.registries import RegisteredArtifact
from app.reporting.section_generator import ContentBlock


def _template(path: Path) -> None:
    document = Document()
    document.add_heading("QCopilot 报告模板", level=1)
    document.add_paragraph("项目：{{project.name}}")
    document.add_paragraph("固定模板说明")
    document.sections[0].header.paragraphs[0].text = "QCopilot 页眉"
    document.sections[0].footer.paragraphs[0].text = "页脚"
    document.save(path)


def test_docx_renderer_writes_real_editable_docx_with_figure_and_table(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    output = tmp_path / "out" / "report.docx"
    image_path = tmp_path / "figure.png"
    _template(template)
    Image.new("RGB", (100, 60), "#bad7e8").save(image_path)
    source = SourceRef(source_type="workflow_artifact", source_id="artifact-1")
    figure = RegisteredArtifact(
        artifact_id="artifact-1",
        artifact_type="map",
        format="png",
        storage_uri="artifact://artifact-1",
        managed_path=str(image_path),
        source_ref=source,
    )
    table = ReportTable(
        report_version_id="version-1",
        table_key="stats",
        title="统计表",
        columns=[{"name": "name"}, {"name": "value"}],
        rows=[{"name": "断层", "value": 15}],
        source_refs=[SourceRef(source_type="data_query", source_id="result-1")],
        section_key="overview",
    )
    document = ReportDocumentIR(
        title="项目报告",
        blocks=[
            ContentBlock(block_type="heading", text="一、项目概况", style_role="h1"),
            ContentBlock(block_type="paragraph", text="项目已完成数据核查。"),
            ContentBlock(
                block_type="figure_ref",
                ref_key="figure-1",
                text="图1-1 边坡图",
            ),
            ContentBlock(block_type="table_ref", ref_key="stats", text="表1-1 统计表"),
        ],
        cross_references=CrossReferenceRegistry(),
    )

    result = DocxRenderer().render(
        template,
        document,
        output,
        bindings={"project.name": "北区项目"},
        figures={"figure-1": figure},
        tables={"stats": table},
    )

    assert result.status == "success"
    assert result.document_path == str(output)
    assert result.figure_count == 1
    assert result.table_count == 1
    rendered = Document(output)
    text = "\n".join(paragraph.text for paragraph in rendered.paragraphs)
    assert "项目：北区项目" in text
    assert "{{project.name}}" not in text
    assert len(rendered.inline_shapes) == 1
    assert len(rendered.tables) == 1
    assert rendered.inline_shapes[0]._inline.docPr.get("descr") == "map artifact-1"
    assert rendered.tables[0].rows[0]._tr.get_or_add_trPr().find(qn("w:tblHeader")) is not None
    assert rendered.sections[0].header.paragraphs[0].text == "QCopilot 页眉"


def test_docx_renderer_rejects_unresolved_placeholder(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    output = tmp_path / "out.docx"
    _template(template)
    document = ReportDocumentIR(
        title="项目报告",
        blocks=[ContentBlock(block_type="paragraph", text="正文")],
    )

    result = DocxRenderer().render(template, document, output)

    assert result.status == "failed"
    assert "{{project.name}}" in result.unresolved_placeholders
    assert output.exists() is False
