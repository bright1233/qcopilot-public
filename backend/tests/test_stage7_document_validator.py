from __future__ import annotations

from pathlib import Path

from docx import Document
from PIL import Image

from app.reporting.assembler import ReportDocumentIR
from app.reporting.document_validator import DocumentArtifactValidator
from app.reporting.docx_renderer import DocxRenderer
from app.reporting.domain import SourceRef
from app.reporting.registries import RegisteredArtifact
from app.reporting.section_generator import ContentBlock


def test_document_validator_accepts_rendered_docx_and_expected_provenance(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    output = tmp_path / "report.docx"
    image = tmp_path / "map.png"
    Image.new("RGB", (40, 30), "#bcd").save(image)
    Document().save(template)
    artifact = RegisteredArtifact(
        artifact_id="artifact-1",
        artifact_type="map",
        format="png",
        storage_uri="artifact://artifact-1",
        managed_path=str(image),
        source_ref=SourceRef(source_type="workflow_artifact", source_id="artifact-1"),
    )
    result = DocxRenderer().render(
        template,
        ReportDocumentIR(
            blocks=[
                ContentBlock(block_type="paragraph", text="[C1] Fact fact-1 artifact-1"),
                ContentBlock(block_type="figure_ref", ref_key="artifact-1"),
            ]
        ),
        output,
        figures={"artifact-1": artifact},
    )
    assert result.status == "success"

    validation = DocumentArtifactValidator().validate(
        output,
        expected_citation_ids=["C1"],
        expected_fact_ids=["fact-1"],
        expected_artifact_ids=["artifact-1"],
    )

    assert validation.status == "valid"
    assert validation.checksum
    assert validation.missing_image_alt_count == 0
    assert validation.missing_table_header_count == 0


def test_document_validator_rejects_placeholder_duplicate_heading_and_missing_headers(
    tmp_path: Path,
) -> None:
    path = tmp_path / "invalid.docx"
    document = Document()
    document.add_heading("1 项目概况", level=1)
    document.add_heading("2 项目概况", level=1)
    document.add_paragraph("{{project.name}} TODO")
    document.add_table(rows=1, cols=1).cell(0, 0).text = "表头"
    document.save(path)

    validation = DocumentArtifactValidator().validate(path)

    assert validation.status == "invalid"
    assert validation.unresolved_placeholders == ["{{project.name}}"]
    assert validation.duplicate_headings == ["项目概况"]
    assert validation.missing_table_header_count == 1
    assert any("debug marker" in error for error in validation.errors)


def test_document_validator_rejects_corrupt_docx(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.docx"
    path.write_bytes(b"not-a-docx")

    validation = DocumentArtifactValidator().validate(path)

    assert validation.status == "invalid"
    assert validation.zip_ok is False
    assert validation.reopened is False
