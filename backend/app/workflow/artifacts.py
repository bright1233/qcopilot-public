from __future__ import annotations

import hashlib
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.workflow.schemas import ArtifactRef, LayerDescriptor


class ArtifactSecurityError(ValueError):
    pass


@dataclass
class StoredArtifact:
    ref: ArtifactRef
    project_id: str
    workflow_run_id: str
    node_run_id: str
    temporary: bool = True
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime | None = None
    provenance: dict[str, Any] = field(default_factory=dict)


class ArtifactStore:
    """Managed artifact storage; callers use IDs/URIs, never arbitrary paths."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or Path(tempfile.gettempdir()) / "qcopilot-artifacts"
        self.root.mkdir(parents=True, exist_ok=True)
        self.records: dict[str, StoredArtifact] = {}

    def put_bytes(
        self,
        content: bytes,
        *,
        project_id: str,
        workflow_run_id: str,
        node_run_id: str,
        artifact_type: str,
        file_format: str,
        metadata: dict[str, Any] | None = None,
        temporary: bool = True,
        ttl_hours: int = 24,
        provenance: dict[str, Any] | None = None,
    ) -> StoredArtifact:
        artifact_id = f"artifact_{uuid4().hex}"
        suffix = f".{file_format.lstrip('.')}" if file_format else ""
        path = self.root / f"{artifact_id}{suffix}"
        path.write_bytes(content)
        checksum = hashlib.sha256(content).hexdigest()
        ref = ArtifactRef(
            id=artifact_id,
            artifact_type=artifact_type,
            format=file_format,
            storage_uri=f"artifact://{artifact_id}",
            metadata={**(metadata or {}), "checksum": checksum, "size_bytes": len(content)},
        )
        record = StoredArtifact(
            ref=ref,
            project_id=project_id,
            workflow_run_id=workflow_run_id,
            node_run_id=node_run_id,
            temporary=temporary,
            expires_at=datetime.now(UTC) + timedelta(hours=ttl_hours) if temporary else None,
            provenance=provenance or {},
        )
        self.records[artifact_id] = record
        return record

    def get(self, artifact_id: str, *, project_id: str) -> StoredArtifact:
        record = self.records.get(artifact_id)
        if record is None or record.project_id != project_id:
            raise ArtifactSecurityError("artifact is not available in this project")
        return record

    def path_for(self, artifact_id: str, *, project_id: str) -> Path:
        self.get(artifact_id, project_id=project_id)
        return self.path_for_external(artifact_id)

    def path_for_external(self, artifact_id: str) -> Path:
        """Resolve a managed artifact after its project has been checked in PostgreSQL."""

        path = self.root / artifact_id
        candidates = list(self.root.glob(f"{artifact_id}.*"))
        if not candidates or not any(item.name.startswith(path.name) for item in candidates):
            raise FileNotFoundError(artifact_id)
        return candidates[0]

    def delete_temporary(self, *, now: datetime | None = None) -> int:
        current = now or datetime.now(UTC)
        removed = 0
        for artifact_id, record in list(self.records.items()):
            if not record.temporary or not record.expires_at or record.expires_at > current:
                continue
            for path in self.root.glob(f"{artifact_id}.*"):
                path.unlink(missing_ok=True)
            self.records.pop(artifact_id, None)
            removed += 1
        return removed


class ResultLayerPublisher:
    """Publishes a spatial artifact as an AI/workflow result layer descriptor."""

    def __init__(self) -> None:
        self.layers: dict[str, LayerDescriptor] = {}

    def publish(
        self,
        artifact: StoredArtifact,
        *,
        name: str,
        layer_type: str,
        geometry_type: str | None = None,
        crs: str | None = None,
        bbox: list[float] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> LayerDescriptor:
        if artifact.project_id not in {artifact.provenance.get("project_id", artifact.project_id)}:
            raise ArtifactSecurityError("artifact project mismatch")
        # Artifact IDs are immutable and globally unique, so deriving the
        # layer ID from them makes publication idempotent across worker retry,
        # API reload and local/Celery execution paths.
        layer_id = f"workflow_layer_{artifact.ref.id[-24:]}"
        descriptor = LayerDescriptor(
            id=layer_id,
            project_id=artifact.project_id,
            name=name,
            layer_type=layer_type,  # type: ignore[arg-type]
            geometry_type=geometry_type,
            crs=crs,
            format=artifact.ref.format,
            storage_uri=artifact.ref.storage_uri,
            bbox=bbox,
            metadata={
                "is_ai": True,
                "source": "workflow",
                "workflow_run_id": artifact.workflow_run_id,
                "node_run_id": artifact.node_run_id,
                "artifact_id": artifact.ref.id,
                "provenance": artifact.provenance,
                **(metadata or {}),
            },
        )
        self.layers[layer_id] = descriptor
        artifact.ref.layer_id = layer_id
        artifact.ref.crs = crs
        artifact.ref.geometry_type = geometry_type
        artifact.ref.bbox = bbox
        return descriptor
