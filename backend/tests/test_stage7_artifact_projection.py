from __future__ import annotations

from app.reporting.artifact_projection import ArtifactProvenanceRenderer
from app.reporting.assembler import ReportDocumentIR
from app.reporting.domain import SourceRef
from app.reporting.registries import RegisteredArtifact


def _artifact(artifact_id: str = "artifact-1") -> RegisteredArtifact:
    return RegisteredArtifact(
        artifact_id=artifact_id,
        artifact_type="map_export",
        format="png",
        storage_uri=f"artifact://{artifact_id}",
        workflow_run_id="workflow-1",
        node_run_id="node-1",
        metadata={"checksum": "abc"},
        provenance={"source_artifact_id": "source-map"},
        source_ref=SourceRef(
            source_type="map_export",
            source_id=artifact_id,
            permission_context="project:project-1",
        ),
    )


def test_artifact_projection_writes_traceable_inventory() -> None:
    result = ArtifactProvenanceRenderer().project(ReportDocumentIR(), [_artifact()])

    assert result.status == "resolved"
    assert result.artifact_ids == ["artifact-1"]
    assert result.document is not None
    text = "\n".join(block.text for block in result.document.blocks)
    assert "artifact-1" in text
    assert "workflow-1" in text
    assert "node-1" in text
    assert "checksum：abc" in text


def test_artifact_projection_rejects_same_id_with_different_provenance() -> None:
    first = _artifact()
    second = first.model_copy(update={"node_run_id": "node-2"})

    result = ArtifactProvenanceRenderer().project(ReportDocumentIR(), [first, second])

    assert result.status == "source_conflict"
    assert result.document is None
