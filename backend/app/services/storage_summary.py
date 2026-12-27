from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import DataAsset, KnowledgeDocument, WorkflowArtifact
from app.db.session import build_engine


def _sum_files(root: Path) -> int:
    if not root.is_dir():
        return 0
    total = 0
    for path in root.rglob("*"):
        if path.is_file():
            try:
                total += path.stat().st_size
            except OSError:
                continue
    return total


def _metadata_size(metadata: dict[str, Any] | None) -> int:
    value = (metadata or {}).get("size_bytes")
    return int(value) if isinstance(value, (int, float)) and value >= 0 else 0


class StorageSummaryService:
    def __init__(
        self,
        database_url: str | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        engine = build_engine(
            database_url or self.settings.stage4_database_url,
            settings=self.settings,
        )
        self.session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def summary(self, project_id: str | None = None) -> dict[str, Any]:
        with self.session_factory() as session:
            asset_statement = select(DataAsset)
            document_statement = select(KnowledgeDocument)
            artifact_statement = select(WorkflowArtifact)
            if project_id:
                asset_statement = asset_statement.where(DataAsset.project_id == project_id)
                document_statement = document_statement.where(
                    KnowledgeDocument.project_id == project_id
                )
                artifact_statement = artifact_statement.where(
                    WorkflowArtifact.project_id == project_id
                )
            assets = session.scalars(asset_statement).all()
            documents = session.scalars(document_statement).all()
            artifacts = session.scalars(artifact_statement).all()

        data_asset_bytes = sum(_metadata_size(item.metadata_json) for item in assets)
        knowledge_document_bytes = sum(max(0, int(item.file_size or 0)) for item in documents)
        workflow_artifact_bytes = sum(
            max(0, int(item.size_bytes or 0)) for item in artifacts
        )
        artifact_root = (
            Path(self.settings.workflow_artifact_root)
            if self.settings.workflow_artifact_root
            else Path(tempfile.gettempdir()) / "qcopilot-artifacts"
        )
        managed_filesystem_bytes = _sum_files(artifact_root)
        artifact_bytes = max(workflow_artifact_bytes, managed_filesystem_bytes)
        measured_bytes = data_asset_bytes + knowledge_document_bytes + artifact_bytes
        capacity_bytes = self.settings.storage_capacity_bytes
        usage_percent = (
            round(measured_bytes / capacity_bytes * 100, 2)
            if capacity_bytes and capacity_bytes > 0
            else None
        )
        return {
            "used_bytes": measured_bytes,
            "capacity_bytes": capacity_bytes,
            "usage_percent": usage_percent,
            "status": "capacity_configured" if capacity_bytes else "measured_only",
            "project_id": project_id,
            "measured_components": {
                "data_assets_bytes": data_asset_bytes,
                "knowledge_documents_bytes": knowledge_document_bytes,
                "workflow_artifacts_bytes": artifact_bytes,
            },
            "measurement_basis": "PostgreSQL recorded sizes plus managed Artifact files",
        }
