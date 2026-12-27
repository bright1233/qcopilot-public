"""Project Workflow Artifact provenance into the final report."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from pydantic import Field

from app.reporting.assembler import ReportDocumentIR
from app.reporting.domain import DomainModel
from app.reporting.registries import RegisteredArtifact
from app.reporting.section_generator import ContentBlock

ArtifactProjectionStatus = Literal["resolved", "source_conflict"]


class ArtifactProjectionResult(DomainModel):
    status: ArtifactProjectionStatus
    document: ReportDocumentIR | None = None
    artifact_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ArtifactProvenanceRenderer:
    """Append a stable, source-backed artifact inventory to the report."""

    def project(
        self,
        document: ReportDocumentIR,
        artifacts: Iterable[RegisteredArtifact],
    ) -> ArtifactProjectionResult:
        records: dict[str, RegisteredArtifact] = {}
        errors: list[str] = []
        for artifact in artifacts:
            existing = records.get(artifact.artifact_id)
            if existing is not None and existing.model_dump(mode="json") != artifact.model_dump(
                mode="json"
            ):
                errors.append(f"artifact source conflict: {artifact.artifact_id}")
            records[artifact.artifact_id] = artifact
        if errors:
            return ArtifactProjectionResult(status="source_conflict", errors=errors)
        base_blocks = [
            block
            for block in document.blocks
            if not block.metadata.get("artifact_appendix")
        ]
        artifact_ids = list(records)
        if artifact_ids:
            base_blocks.append(
                ContentBlock(
                    block_type="heading",
                    text="Workflow Artifact 清单",
                    style_role="h1",
                    metadata={"artifact_appendix": True},
                )
            )
            for artifact_id in artifact_ids:
                artifact = records[artifact_id]
                checksum = str(artifact.metadata.get("checksum") or "")
                text = (
                    f"Artifact：{artifact.artifact_id}｜类型：{artifact.artifact_type}｜"
                    f"格式：{artifact.format}｜Workflow Run：{artifact.workflow_run_id or '—'}｜"
                    f"Node Run：{artifact.node_run_id or '—'}｜URI：{artifact.storage_uri}"
                )
                if checksum:
                    text += f"｜checksum：{checksum}"
                base_blocks.append(
                    ContentBlock(
                        block_type="paragraph",
                        text=text,
                        artifact_ids=[artifact.artifact_id],
                        source_refs=[artifact.source_ref],
                        metadata={
                            "artifact_appendix": True,
                            "artifact_id": artifact.artifact_id,
                        },
                    )
                )
        return ArtifactProjectionResult(
            status="resolved",
            document=document.model_copy(update={"blocks": base_blocks}),
            artifact_ids=artifact_ids,
        )
