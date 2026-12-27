"""Report-level citation and artifact provenance validation."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from pathlib import Path

from pydantic import Field

from app.rag.evidence import Citation as Stage5Citation
from app.rag.evidence import CitationValidator as Stage5CitationValidator
from app.rag.evidence import Evidence as Stage5Evidence
from app.reporting.domain import DomainModel, ReportCitation, ReportClaim
from app.reporting.registries import EvidenceRecord, RegisteredArtifact


class CitationValidationResult(DomainModel):
    valid: bool
    citations: list[ReportCitation] = Field(default_factory=list)
    invalid_citation_count: int = 0
    invalid_citation_rate: float = Field(ge=0, le=1)
    errors: list[str] = Field(default_factory=list)


class CitationValidator:
    """Validate Stage 5 citations without creating new citation identities."""

    _CITATION_REF = re.compile(r"\[([^\]]+)\]")

    def __init__(self) -> None:
        self._stage5_validator = Stage5CitationValidator()

    def validate(
        self,
        records: Iterable[EvidenceRecord],
        *,
        report_id: str,
        report_version_id: str,
        section_id: str,
        claims: Iterable[ReportClaim] = (),
    ) -> CitationValidationResult:
        record_list = list(records)
        valid_citations: list[ReportCitation] = []
        errors: list[str] = []
        invalid_count = 0
        valid_ids: set[str] = set()
        for record in record_list:
            record_errors = self._validate_record(record)
            if record_errors:
                invalid_count += 1
                errors.extend(f"{record.citation_id}: {error}" for error in record_errors)
                continue
            valid_ids.add(record.citation_id)
            valid_citations.append(
                ReportCitation(
                    report_version_id=report_version_id,
                    section_id=section_id,
                    citation_id=record.citation_id,
                    document_id=record.document_id,
                    document_title=record.document_title,
                    page_start=record.page_start,
                    page_end=record.page_end,
                    chunk_id=record.chunk_id,
                    evidence_id=record.evidence_id or None,
                    source_version=record.source_ref.source_version,
                )
            )
        for claim in claims:
            for citation_id in self._CITATION_REF.findall(claim.text):
                if citation_id.startswith("C") and citation_id not in valid_ids:
                    invalid_count += 1
                    errors.append(
                        f"{claim.id}: citation reference is not registered: {citation_id}"
                    )
        total = len(record_list) + sum(
            1
            for claim in claims
            for citation_id in self._CITATION_REF.findall(claim.text)
            if citation_id.startswith("C")
        )
        return CitationValidationResult(
            valid=invalid_count == 0,
            citations=valid_citations,
            invalid_citation_count=invalid_count,
            invalid_citation_rate=invalid_count / total if total else 0.0,
            errors=errors,
        )

    def _validate_record(self, record: EvidenceRecord) -> list[str]:
        errors: list[str] = []
        if not record.evidence_id:
            return ["evidence_id is required; no evidence identity may be invented"]
        try:
            citation = Stage5Citation.model_validate(record.citation)
            evidence = Stage5Evidence(
                evidence_id=record.evidence_id,
                chunk_id=record.chunk_id,
                document_id=record.document_id,
                document_title=record.document_title,
                heading_path=list(record.evidence.get("heading_path", [])),
                page_start=record.page_start,
                page_end=record.page_end,
                content=str(record.evidence.get("content") or ""),
                retrieval_scores=dict(record.evidence.get("retrieval_scores", {})),
                metadata=dict(record.evidence.get("metadata", {})),
            )
        except ValueError as exc:
            return [f"Stage 5 citation shape is invalid: {exc}"]
        if citation.citation_id != record.citation_id:
            errors.append("citation_id does not match the registered Stage 5 citation")
        if citation.document_id != record.document_id or citation.chunk_id != record.chunk_id:
            errors.append("citation document/chunk does not match the evidence registry")
        if citation.page_start != record.page_start or citation.page_end != record.page_end:
            errors.append("citation page range does not match the evidence registry")
        stage5_result = self._stage5_validator.validate(
            f"[{record.citation_id}]",
            [evidence],
            [citation],
            require_citations=True,
        )
        if not stage5_result.valid:
            errors.extend(stage5_result.errors)
        return errors


class ArtifactValidationItem(DomainModel):
    artifact_id: str
    valid: bool
    errors: list[str] = Field(default_factory=list)


class ArtifactProvenanceValidationResult(DomainModel):
    valid: bool
    valid_artifact_count: int
    invalid_artifact_count: int
    artifacts: list[ArtifactValidationItem] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ArtifactProvenanceValidator:
    """Reject missing, unauthorized, unprovenanced or unhealthy artifacts."""

    def validate(
        self,
        artifacts: Iterable[RegisteredArtifact],
        *,
        project_id: str,
    ) -> ArtifactProvenanceValidationResult:
        items: list[ArtifactValidationItem] = []
        errors: list[str] = []
        for artifact in artifacts:
            item_errors = self._validate_artifact(artifact, project_id)
            item = ArtifactValidationItem(
                artifact_id=artifact.artifact_id,
                valid=not item_errors,
                errors=item_errors,
            )
            items.append(item)
            errors.extend(f"{artifact.artifact_id}: {error}" for error in item_errors)
        invalid_count = sum(not item.valid for item in items)
        return ArtifactProvenanceValidationResult(
            valid=invalid_count == 0,
            valid_artifact_count=len(items) - invalid_count,
            invalid_artifact_count=invalid_count,
            artifacts=items,
            errors=errors,
        )

    @staticmethod
    def _validate_artifact(artifact: RegisteredArtifact, project_id: str) -> list[str]:
        errors: list[str] = []
        if artifact.source_ref.permission_context != f"project:{project_id}":
            errors.append("permission context does not authorize this project")
        if not artifact.managed_path:
            errors.append("managed artifact path is missing")
        else:
            path = Path(artifact.managed_path)
            if not path.is_file():
                errors.append("artifact file does not exist")
            else:
                expected_checksum = str(artifact.metadata.get("checksum") or "").strip()
                if expected_checksum:
                    digest = hashlib.sha256(path.read_bytes()).hexdigest()
                    if digest != expected_checksum:
                        errors.append("artifact file checksum mismatch")
        if artifact.source_ref.source_type == "workflow_artifact":
            if not artifact.workflow_run_id or not artifact.node_run_id:
                errors.append("workflow artifact provenance is incomplete")
            if artifact.storage_uri != f"artifact://{artifact.artifact_id}":
                errors.append("workflow artifact storage URI is not managed")
        if artifact.source_ref.source_type == "map_export":
            if not artifact.provenance.get("source_artifact_id"):
                errors.append("map export must retain its source Workflow Artifact")
        return errors
