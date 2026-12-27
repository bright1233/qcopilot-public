from __future__ import annotations

import hashlib
from pathlib import Path

from app.reporting.domain import ReportClaim, SourceRef
from app.reporting.registries import EvidenceRecord, RegisteredArtifact
from app.reporting.validators import ArtifactProvenanceValidator, CitationValidator


def _citation_record() -> EvidenceRecord:
    citation = {
        "citation_id": "C1",
        "document_id": "doc-1",
        "document_title": "勘查报告",
        "chunk_id": "chunk-1",
        "page_start": 3,
        "page_end": 4,
        "quote_preview": "边坡稳定性资料",
    }
    return EvidenceRecord(
        citation_id="C1",
        evidence_id="E1",
        document_id="doc-1",
        document_title="勘查报告",
        chunk_id="chunk-1",
        page_start=3,
        page_end=4,
        citation=citation,
        evidence={
            "evidence_id": "E1",
            "document_id": "doc-1",
            "chunk_id": "chunk-1",
            "content": "边坡稳定性资料",
        },
        source_ref=SourceRef(source_type="rag_evidence", source_id="C1"),
    )


def test_citation_validator_reuses_stage5_identity_and_page() -> None:
    record = _citation_record()
    claim = ReportClaim(
        report_version_id="version-1",
        section_id="section-1",
        claim_type="document_fact",
        text="资料记载边坡稳定性[C1]。",
        source_refs=[record.source_ref],
    )

    result = CitationValidator().validate(
        [record],
        report_id="report-1",
        report_version_id="version-1",
        section_id="section-1",
        claims=[claim],
    )

    assert result.valid is True
    assert result.invalid_citation_rate == 0
    assert result.citations[0].citation_id == "C1"
    assert result.citations[0].evidence_id == "E1"


def test_citation_validator_rejects_invalid_page_in_original_citation() -> None:
    valid = _citation_record()
    invalid = valid.model_copy(deep=True)
    invalid.citation["page_start"] = 0

    result = CitationValidator().validate(
        [valid, invalid],
        report_id="report-1",
        report_version_id="version-1",
        section_id="section-1",
    )

    assert result.valid is False
    assert result.invalid_citation_count == 1
    assert result.invalid_citation_rate == 0.5
    assert any("Stage 5 citation shape" in error for error in result.errors)


def test_artifact_provenance_validator_checks_file_permission_and_workflow_lineage(
    tmp_path: Path,
) -> None:
    content = b"map-by-workflow"
    path = tmp_path / "artifact-1.png"
    path.write_bytes(content)
    artifact = RegisteredArtifact(
        artifact_id="artifact-1",
        artifact_type="map",
        format="png",
        storage_uri="artifact://artifact-1",
        managed_path=str(path),
        workflow_run_id="run-1",
        node_run_id="node-1",
        metadata={"checksum": hashlib.sha256(content).hexdigest()},
        source_ref=SourceRef(
            source_type="workflow_artifact",
            source_id="artifact-1",
            permission_context="project:project-1",
        ),
    )
    result = ArtifactProvenanceValidator().validate([artifact], project_id="project-1")

    assert result.valid is True
    assert result.valid_artifact_count == 1


def test_artifact_provenance_validator_rejects_missing_or_unauthorized_artifact() -> None:
    artifact = RegisteredArtifact(
        artifact_id="artifact-2",
        artifact_type="map",
        format="png",
        storage_uri="artifact://artifact-2",
        managed_path="D:/not-approved/artifact-2.png",
        workflow_run_id="run-2",
        node_run_id="node-2",
        source_ref=SourceRef(
            source_type="workflow_artifact",
            source_id="artifact-2",
            permission_context="project:foreign-project",
        ),
    )

    result = ArtifactProvenanceValidator().validate([artifact], project_id="project-1")

    assert result.valid is False
    assert result.invalid_artifact_count == 1
    assert any("permission context" in error for error in result.errors)
    assert any("does not exist" in error for error in result.errors)
