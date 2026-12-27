from __future__ import annotations

import io
import zipfile

import pytest
from docx import Document

from app.reporting.template_parser import DocxTemplateParser, TemplateSecurityError


def _template_bytes() -> bytes:
    document = Document()
    document.add_heading("1 项目概况", level=1)
    document.add_paragraph("项目：{{project.name}}；日期：{{report.date}}")
    document.add_paragraph("{{figure.slope_map}}")
    document.add_heading("2 监测分析", level=1)
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "监测点"
    table.cell(0, 1).text = "数量"
    table.cell(1, 0).text = "{{table.monitoring_summary}}"
    table.cell(1, 1).text = "{{data.query.monitoring_count}}"
    document.sections[0].header.paragraphs[0].text = "{{project.name}}"
    document.sections[0].footer.paragraphs[0].text = "内部模板"
    stream = io.BytesIO()
    document.save(stream)
    return stream.getvalue()


def _unsafe_package(
    *, relationship: str | None = None, traversal: bool = False, bomb: bool = False
) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", "<Types/>")
        package.writestr("word/document.xml", "<document/>")
        if relationship:
            package.writestr("_rels/.rels", relationship)
        if traversal:
            package.writestr("../escape.txt", "unsafe")
        if bomb:
            package.writestr("word/media/huge.bin", b"A" * 10000)
    return stream.getvalue()


def test_parser_extracts_heading_placeholder_table_header_footer_and_style() -> None:
    definition = DocxTemplateParser().parse_bytes(
        _template_bytes(),
        template_id="uploaded_slope",
        version=3,
        report_type="slope_stability",
    )

    assert definition.version == 3
    assert [section.section_key for section in definition.section_schema] == ["1", "2"]
    assert {item.key for item in definition.placeholders} >= {
        "project.name",
        "report.date",
        "figure.slope_map",
        "table.monitoring_summary",
        "data.query.monitoring_count",
    }
    assert definition.figure_slots[0].figure_key == "slope_map"
    assert definition.table_slots[0].table_key == "monitoring_summary"
    assert definition.header_footer_schema["headers"] == ["{{project.name}}"]
    assert definition.header_footer_schema["footers"] == ["内部模板"]
    assert definition.style_schema["styles"]


def test_parser_rejects_docm_external_relationship_and_traversal() -> None:
    parser = DocxTemplateParser()
    with pytest.raises(TemplateSecurityError, match="only .docx"):
        parser.parse_file(
            "unsafe.docm",
            template_id="unsafe",
            version=1,
            report_type="custom",
        )

    relationship = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" TargetMode="External" Target="https://evil.example" />'
        "</Relationships>"
    )
    with pytest.raises(TemplateSecurityError, match="external"):
        parser.parse_bytes(
            _unsafe_package(relationship=relationship),
            template_id="unsafe",
            version=1,
            report_type="custom",
        )

    with pytest.raises(TemplateSecurityError, match="traversal"):
        parser.parse_bytes(
            _unsafe_package(traversal=True),
            template_id="unsafe",
            version=1,
            report_type="custom",
        )


def test_parser_rejects_zip_bomb_ratio() -> None:
    parser = DocxTemplateParser(max_compression_ratio=2)
    with pytest.raises(TemplateSecurityError, match="compression ratio"):
        parser.parse_bytes(
            _unsafe_package(traversal=False, bomb=True),
            template_id="unsafe",
            version=1,
            report_type="custom",
        )
