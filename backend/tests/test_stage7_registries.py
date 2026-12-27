from __future__ import annotations

from app.reporting.domain import ReportFact, SourceRef
from app.reporting.registries import (
    ArtifactRegistry,
    EvidenceRegistry,
    FactRegistry,
    SourceSnapshot,
)


def _ref(source_type: str, source_id: str, **metadata) -> SourceRef:
    return SourceRef(source_type=source_type, source_id=source_id, metadata=metadata)


def test_source_snapshot_is_deterministic_and_freezes_real_ids() -> None:
    template = _ref("template_version", "slope-v1", version="1")
    project = _ref("project_metadata", "project-1", version="2026-08-16")
    query = _ref("data_query", "result-2")
    file_ref = _ref("project_file", "file-1")

    first = SourceSnapshot.capture(
        snapshot_id="snapshot-1",
        project_id="project-1",
        template_ref=template,
        project_metadata_ref=project,
        data_query_refs=[query],
        project_file_refs=[file_ref],
    )
    second = SourceSnapshot.capture(
        snapshot_id="snapshot-2",
        project_id="project-1",
        template_ref=template,
        project_metadata_ref=project,
        project_file_refs=[file_ref],
        data_query_refs=[query],
    )

    assert first.fingerprint == second.fingerprint
    assert first.selected_file_ids == ["file-1"]
    assert {item.source_id for item in first.all_source_refs()} == {
        "slope-v1",
        "project-1",
        "result-2",
        "file-1",
    }


def test_fact_registry_retains_conflicting_values_without_selecting_one() -> None:
    registry = FactRegistry()
    first = ReportFact(
        report_version_id="version-1",
        fact_key="fault_count",
        value=15,
        unit="条",
        value_type="integer",
        source_type="data_query",
        source_ref=_ref("data_query", "result-15"),
    )
    second = first.model_copy(
        deep=True,
        update={"id": "fact-2", "value": 14, "source_ref": _ref("rag_evidence", "C-14")},
    )

    assert registry.register(first).status == "registered"
    assert registry.register(first).status == "duplicate"
    assert registry.register(second).status == "source_conflict"
    lookup = registry.lookup("fault_count")
    assert lookup.status == "source_conflict"
    assert {fact.value for fact in lookup.facts} == {14, 15}
    assert {ref.source_id for ref in lookup.source_refs} == {"result-15", "C-14"}


def test_evidence_registry_requires_real_page_and_matching_chunk() -> None:
    registry = EvidenceRegistry()
    citation = {
        "citation_id": "C-17",
        "document_id": "doc-17",
        "document_title": "勘查报告",
        "chunk_id": "chunk-17",
        "page_start": 12,
        "page_end": 13,
    }
    evidence = {
        "evidence_id": "E-17",
        "document_id": "doc-17",
        "chunk_id": "chunk-17",
        "content": "边坡稳定性资料",
    }
    result = registry.register(citation, evidence, _ref("rag_evidence", "C-17"))
    duplicate = registry.register(citation, evidence, _ref("rag_evidence", "C-17"))
    invalid = registry.register(
        {**citation, "citation_id": "C-no-page", "page_start": None},
        evidence,
        _ref("rag_evidence", "C-no-page"),
    )

    assert result.status == "registered"
    assert duplicate.status == "duplicate"
    assert invalid.status == "invalid"
    assert registry.get("C-17") is not None


def test_artifact_registry_preserves_workflow_provenance() -> None:
    registry = ArtifactRegistry()
    artifact = {
        "id": "artifact-1",
        "project_id": "project-1",
        "workflow_run_id": "run-1",
        "node_run_id": "node-1",
        "artifact_type": "map",
        "format": "png",
        "storage_uri": "artifact://artifact-1",
        "metadata": {"checksum": "abc"},
    }

    result = registry.register(
        artifact, _ref("workflow_artifact", "artifact-1"), managed_path="D:/managed/artifact-1.png"
    )
    conflict = registry.register(
        {**artifact, "workflow_run_id": "run-2"},
        _ref("workflow_artifact", "artifact-1"),
        managed_path="D:/managed/artifact-1.png",
    )

    assert result.status == "registered"
    assert conflict.status == "source_conflict"
    registered = registry.get("artifact-1")
    assert registered is not None
    assert registered.workflow_run_id == "run-1"
    assert registered.source_ref.source_id == "artifact-1"
