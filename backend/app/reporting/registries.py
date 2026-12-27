"""Immutable-source snapshots and controlled report registries.

These registries are the only inputs a later Section Generator should use.  A
registry entry is accepted only when it carries a source reference from an
existing QCopilot subsystem.  Conflicting facts are retained and surfaced as
``source_conflict``; the registry never picks a winner implicitly.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from app.reporting.domain import DomainModel, ReportFact, SourceRef


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


class SourceSnapshot(DomainModel):
    """Frozen identifiers used to explain which sources produced a report."""

    snapshot_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    captured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    template_ref: SourceRef
    project_metadata_ref: SourceRef
    knowledge_base_refs: list[SourceRef] = Field(default_factory=list)
    data_query_refs: list[SourceRef] = Field(default_factory=list)
    workflow_artifact_refs: list[SourceRef] = Field(default_factory=list)
    project_file_refs: list[SourceRef] = Field(default_factory=list)
    manual_input_refs: list[SourceRef] = Field(default_factory=list)
    selected_file_ids: list[str] = Field(default_factory=list)
    fingerprint: str = ""

    @model_validator(mode="after")
    def validate_and_fingerprint(self) -> SourceSnapshot:
        if self.project_metadata_ref.source_type != "project_metadata":
            raise ValueError("project_metadata_ref must reference project metadata")
        if self.template_ref.source_type != "template_version":
            raise ValueError("template_ref must reference a template version")
        for source_ref in self.project_file_refs:
            if source_ref.source_type != "project_file":
                raise ValueError("project_file_refs must reference project files")
        for source_ref in self.data_query_refs:
            if source_ref.source_type != "data_query":
                raise ValueError("data_query_refs must reference data.query results")
        for source_ref in self.workflow_artifact_refs:
            if source_ref.source_type != "workflow_artifact":
                raise ValueError("workflow_artifact_refs must reference Workflow artifacts")
        if not self.fingerprint:
            object.__setattr__(self, "fingerprint", self.compute_fingerprint())
        return self

    @classmethod
    def capture(
        cls,
        *,
        snapshot_id: str,
        project_id: str,
        template_ref: SourceRef,
        project_metadata_ref: SourceRef,
        knowledge_base_refs: list[SourceRef] | None = None,
        data_query_refs: list[SourceRef] | None = None,
        workflow_artifact_refs: list[SourceRef] | None = None,
        project_file_refs: list[SourceRef] | None = None,
        manual_input_refs: list[SourceRef] | None = None,
    ) -> SourceSnapshot:
        files = project_file_refs or []
        return cls(
            snapshot_id=snapshot_id,
            project_id=project_id,
            template_ref=template_ref,
            project_metadata_ref=project_metadata_ref,
            knowledge_base_refs=sorted(knowledge_base_refs or [], key=lambda item: item.source_id),
            data_query_refs=sorted(data_query_refs or [], key=lambda item: item.source_id),
            workflow_artifact_refs=sorted(
                workflow_artifact_refs or [], key=lambda item: item.source_id
            ),
            project_file_refs=sorted(files, key=lambda item: item.source_id),
            manual_input_refs=sorted(manual_input_refs or [], key=lambda item: item.source_id),
            selected_file_ids=sorted(item.source_id for item in files),
        )

    def all_source_refs(self) -> list[SourceRef]:
        return [
            self.template_ref,
            self.project_metadata_ref,
            *self.knowledge_base_refs,
            *self.data_query_refs,
            *self.workflow_artifact_refs,
            *self.project_file_refs,
            *self.manual_input_refs,
        ]

    def compute_fingerprint(self) -> str:
        payload = {
            "project_id": self.project_id,
            "template_ref": self.template_ref.model_dump(mode="json"),
            "project_metadata_ref": self.project_metadata_ref.model_dump(mode="json"),
            "knowledge_base_refs": [
                item.model_dump(mode="json") for item in self.knowledge_base_refs
            ],
            "data_query_refs": [item.model_dump(mode="json") for item in self.data_query_refs],
            "workflow_artifact_refs": [
                item.model_dump(mode="json") for item in self.workflow_artifact_refs
            ],
            "project_file_refs": [item.model_dump(mode="json") for item in self.project_file_refs],
            "manual_input_refs": [item.model_dump(mode="json") for item in self.manual_input_refs],
        }
        return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


RegistryStatus = Literal["registered", "duplicate", "source_conflict", "invalid"]


class RegistryResult(DomainModel):
    status: RegistryStatus
    key: str
    message: str = ""


class FactLookup(DomainModel):
    fact_key: str
    status: Literal["resolved", "missing", "source_conflict"]
    fact: ReportFact | None = None
    facts: list[ReportFact] = Field(default_factory=list)
    source_refs: list[SourceRef] = Field(default_factory=list)
    message: str = ""


class FactRegistry:
    """Registry for source-backed facts with explicit conflict handling."""

    def __init__(self) -> None:
        self._facts: dict[str, list[ReportFact]] = {}

    def register(self, fact: ReportFact) -> RegistryResult:
        entries = self._facts.setdefault(fact.fact_key, [])
        for existing in entries:
            if self._same_fact(existing, fact):
                return RegistryResult(status="duplicate", key=fact.fact_key)
        conflict = any(self._value_key(existing) != self._value_key(fact) for existing in entries)
        entries.append(fact)
        return RegistryResult(
            status="source_conflict" if conflict else "registered",
            key=fact.fact_key,
            message="different source values are retained; explicit conflict resolution is required"
            if conflict
            else "",
        )

    def register_many(self, facts: list[ReportFact]) -> list[RegistryResult]:
        return [self.register(fact) for fact in facts]

    def lookup(self, fact_key: str) -> FactLookup:
        entries = list(self._facts.get(fact_key, []))
        if not entries:
            return FactLookup(fact_key=fact_key, status="missing", message="fact is not registered")
        value_keys = {self._value_key(fact) for fact in entries}
        refs = [fact.source_ref for fact in entries]
        if len(value_keys) > 1:
            return FactLookup(
                fact_key=fact_key,
                status="source_conflict",
                facts=entries,
                source_refs=refs,
                message="multiple source values exist for the same fact key",
            )
        return FactLookup(
            fact_key=fact_key,
            status="resolved",
            fact=entries[0],
            facts=entries,
            source_refs=refs,
        )

    def all(self) -> list[ReportFact]:
        return [fact for entries in self._facts.values() for fact in entries]

    @staticmethod
    def _value_key(fact: ReportFact) -> str:
        return _canonical({"value": fact.value, "unit": fact.unit})

    @classmethod
    def _same_fact(cls, left: ReportFact, right: ReportFact) -> bool:
        return cls._value_key(left) == cls._value_key(right) and left.source_ref.model_dump(
            mode="json"
        ) == right.source_ref.model_dump(mode="json")


class EvidenceRecord(DomainModel):
    citation_id: str = Field(min_length=1)
    evidence_id: str = ""
    document_id: str = Field(min_length=1)
    document_title: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    page_start: int = Field(ge=1)
    page_end: int | None = Field(default=None, ge=1)
    citation: dict[str, Any] = Field(default_factory=dict)
    evidence: dict[str, Any] = Field(default_factory=dict)
    source_ref: SourceRef

    @model_validator(mode="after")
    def validate_page_range(self) -> EvidenceRecord:
        if self.page_end is not None and self.page_end < self.page_start:
            raise ValueError("evidence page range is invalid")
        if self.source_ref.source_type != "rag_evidence":
            raise ValueError("evidence source_ref must reference rag evidence")
        if self.source_ref.source_id != self.citation_id:
            raise ValueError("evidence source_ref must use the real citation_id")
        return self


class EvidenceRegistry:
    """Registry of real Stage 5 citations and their retrieved evidence."""

    def __init__(self) -> None:
        self._records: dict[str, EvidenceRecord] = {}

    def register(
        self,
        citation: dict[str, Any],
        evidence: dict[str, Any],
        source_ref: SourceRef,
    ) -> RegistryResult:
        citation_id = str(citation.get("citation_id") or "").strip()
        document_id = str(citation.get("document_id") or "").strip()
        document_title = str(citation.get("document_title") or "").strip()
        chunk_id = str(citation.get("chunk_id") or "").strip()
        page_start = citation.get("page_start")
        page_end = citation.get("page_end")
        if not citation_id or not document_id or not document_title or not chunk_id:
            return RegistryResult(
                status="invalid",
                key=citation_id or "unknown",
                message="citation identity is incomplete",
            )
        if not isinstance(page_start, int) or page_start < 1:
            return RegistryResult(
                status="invalid", key=citation_id, message="citation has no valid page_start"
            )
        if page_end is not None and (not isinstance(page_end, int) or page_end < page_start):
            return RegistryResult(
                status="invalid", key=citation_id, message="citation page range is invalid"
            )
        if str(evidence.get("document_id") or "") != document_id:
            return RegistryResult(
                status="invalid", key=citation_id, message="citation/evidence document mismatch"
            )
        if str(evidence.get("chunk_id") or "") != chunk_id:
            return RegistryResult(
                status="invalid", key=citation_id, message="citation/evidence chunk mismatch"
            )
        try:
            record = EvidenceRecord(
                citation_id=citation_id,
                evidence_id=str(evidence.get("evidence_id") or ""),
                document_id=document_id,
                document_title=document_title,
                chunk_id=chunk_id,
                page_start=page_start,
                page_end=page_end,
                citation=dict(citation),
                evidence=dict(evidence),
                source_ref=source_ref,
            )
        except ValueError as exc:
            return RegistryResult(status="invalid", key=citation_id, message=str(exc))
        existing = self._records.get(citation_id)
        if existing is not None:
            if existing.model_dump(mode="json") == record.model_dump(mode="json"):
                return RegistryResult(status="duplicate", key=citation_id)
            return RegistryResult(
                status="source_conflict",
                key=citation_id,
                message="citation ID maps to different evidence",
            )
        self._records[citation_id] = record
        return RegistryResult(status="registered", key=citation_id)

    def get(self, citation_id: str) -> EvidenceRecord | None:
        return self._records.get(citation_id)

    def all(self) -> list[EvidenceRecord]:
        return list(self._records.values())


class RegisteredArtifact(DomainModel):
    artifact_id: str = Field(min_length=1)
    artifact_type: str = Field(min_length=1)
    format: str = Field(min_length=1)
    storage_uri: str = Field(min_length=1)
    managed_path: str | None = None
    workflow_run_id: str | None = None
    node_run_id: str | None = None
    tool_name: str | None = None
    layer_id: str | None = None
    crs: str | None = None
    bbox: list[float] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)
    source_ref: SourceRef

    @model_validator(mode="after")
    def validate_provenance(self) -> RegisteredArtifact:
        if self.source_ref.source_id != self.artifact_id:
            raise ValueError("artifact source_ref must use the real artifact ID")
        if self.source_ref.source_type == "workflow_artifact" and not self.storage_uri.startswith(
            "artifact://"
        ):
            raise ValueError("workflow artifact must use a managed artifact URI")
        return self


class ArtifactRegistry:
    """Registry of workflow/project artifacts with provenance intact."""

    def __init__(self) -> None:
        self._records: dict[str, RegisteredArtifact] = {}

    def register(
        self,
        artifact: dict[str, Any],
        source_ref: SourceRef,
        *,
        managed_path: str | None = None,
    ) -> RegistryResult:
        artifact_id = str(artifact.get("id") or artifact.get("artifact_id") or "").strip()
        metadata = dict(artifact.get("metadata") or {})
        for key in ("checksum", "size_bytes"):
            if artifact.get(key) is not None:
                metadata.setdefault(key, artifact[key])
        try:
            record = RegisteredArtifact(
                artifact_id=artifact_id,
                artifact_type=str(artifact.get("artifact_type") or ""),
                format=str(artifact.get("format") or ""),
                storage_uri=str(artifact.get("storage_uri") or ""),
                managed_path=managed_path,
                workflow_run_id=str(artifact.get("workflow_run_id") or "") or None,
                node_run_id=str(artifact.get("node_run_id") or "") or None,
                tool_name=str(artifact.get("tool_name") or "") or None,
                layer_id=str(artifact.get("layer_id") or "") or None,
                crs=str(artifact.get("crs") or "") or None,
                bbox=artifact.get("bbox"),
                metadata=metadata,
                provenance=dict(artifact.get("provenance") or {}),
                source_ref=source_ref,
            )
        except (TypeError, ValueError) as exc:
            return RegistryResult(status="invalid", key=artifact_id or "unknown", message=str(exc))
        existing = self._records.get(record.artifact_id)
        if existing is not None:
            if existing.model_dump(mode="json") == record.model_dump(mode="json"):
                return RegistryResult(status="duplicate", key=record.artifact_id)
            return RegistryResult(
                status="source_conflict",
                key=record.artifact_id,
                message="artifact ID maps to different provenance",
            )
        self._records[record.artifact_id] = record
        return RegistryResult(status="registered", key=record.artifact_id)

    def get(self, artifact_id: str) -> RegisteredArtifact | None:
        return self._records.get(artifact_id)

    def all(self) -> list[RegisteredArtifact]:
        return list(self._records.values())
