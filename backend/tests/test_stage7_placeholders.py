from __future__ import annotations

import io

from docx import Document

from app.reporting.assembler import ReportDocumentIR
from app.reporting.docx_renderer import DocxRenderer
from app.reporting.placeholders import PlaceholderLexer
from app.reporting.template_parser import DocxTemplateParser


def test_placeholder_lexer_recognizes_modern_legacy_and_unkeyed_markers() -> None:
    lexer = PlaceholderLexer()

    tokens = lexer.scan("A {{ project.name }} B【待补充：project.location】C【待补充】")

    assert [(item.key, item.syntax) for item in tokens] == [
        ("project.name", "modern"),
        ("project.location", "legacy"),
        ("__unresolved__", "legacy_marker"),
    ]
    assert lexer.contains("【待补充：figure.hazard_map】") is True


def test_placeholder_lexer_replaces_both_keyed_syntaxes_and_preserves_unknown() -> None:
    lexer = PlaceholderLexer()

    rendered = lexer.replace(
        "{{project.name}} /【待补充：project.location】/ {{missing}}",
        {"project.name": "项目 A", "project.location": "北区"},
    )

    assert rendered == "项目 A /北区/ {{missing}}"


def test_template_parser_collects_legacy_placeholder() -> None:
    document = Document()
    document.add_heading("项目概况", level=1)
    document.add_paragraph("项目：【待补充：project.name】")
    stream = io.BytesIO()
    document.save(stream)

    definition = DocxTemplateParser().parse_bytes(
        stream.getvalue(),
        template_id="legacy-template",
        version=1,
        report_type="custom",
    )

    assert {item.key for item in definition.placeholders} == {"project.name"}
    assert definition.fixed_paragraphs == []


def test_docx_renderer_rejects_legacy_placeholder_after_render(tmp_path) -> None:
    template = tmp_path / "template.docx"
    output = tmp_path / "out.docx"
    document = Document()
    document.add_paragraph("项目：【待补充：project.name】")
    document.save(template)

    result = DocxRenderer().render(
        template,
        document=ReportDocumentIR(),
        output_path=output,
    )

    assert result.status == "failed"
    assert "【待补充：project.name】" in result.unresolved_placeholders
