from __future__ import annotations

from pathlib import Path

from docx import Document

from app.reporting.assembler import ReportDocumentIR
from app.reporting.docx_renderer import DocxRenderer
from app.reporting.section_generator import ContentBlock
from app.reporting.template_compiler import TemplateCompiler


def _template(path: Path) -> None:
    document = Document()
    document.add_heading("模板标题", level=1)
    document.add_paragraph("模板正文不应被重复复制")
    document.add_table(rows=1, cols=1).cell(0, 0).text = "模板表格"
    document.sections[0].header.paragraphs[0].text = "模板页眉"
    document.sections[0].footer.paragraphs[0].text = "模板页脚"
    document.save(path)


def test_template_compiler_removes_body_and_keeps_section_properties(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    _template(template)
    document = Document(template)

    result = TemplateCompiler().compile_document(document)

    assert result.status == "compiled"
    assert result.removed_body_elements >= 3
    assert result.preserved_section_properties == 1
    assert document.paragraphs == []
    assert document.tables == []
    assert len(document.sections) == 1
    assert document.sections[0].header.paragraphs[0].text == "模板页眉"


def test_renderer_compiled_mode_does_not_duplicate_template_body(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    output = tmp_path / "out.docx"
    _template(template)
    document = ReportDocumentIR(
        title="报告",
        blocks=[
            ContentBlock(block_type="heading", text="1 项目概况", style_role="h1"),
            ContentBlock(block_type="paragraph", text="受控生成正文"),
        ],
    )

    result = DocxRenderer().render(
        template,
        document,
        output,
        compile_template_body=True,
    )

    assert result.status == "success"
    rendered = Document(output)
    text = "\n".join(paragraph.text for paragraph in rendered.paragraphs)
    assert "模板标题" not in text
    assert "模板正文不应被重复复制" not in text
    assert "受控生成正文" in text
    assert len(rendered.tables) == 0
    assert rendered.sections[0].header.paragraphs[0].text == "模板页眉"
    assert rendered.sections[0].footer.paragraphs[0].text == "模板页脚"
