from __future__ import annotations

from pathlib import Path

from app.api.v1 import knowledge
from app.core.config import settings
from app.rag.storage import LocalFileStorage, MemoryFileStorage


def test_production_knowledge_pipeline_uses_persistent_storage(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "runtime_profile", "production")
    monkeypatch.setattr(settings, "repository", "postgres")
    monkeypatch.setattr(settings, "workflow_artifact_root", str(tmp_path))
    knowledge._knowledge_storage.cache_clear()
    knowledge._ingestion_pipeline.cache_clear()

    storage = knowledge._knowledge_storage()

    assert isinstance(storage, LocalFileStorage)
    assert storage.root == (tmp_path / "knowledge-files").resolve()
    knowledge._knowledge_storage.cache_clear()
    knowledge._ingestion_pipeline.cache_clear()


def test_development_memory_runtime_keeps_explicit_memory_storage(monkeypatch) -> None:
    monkeypatch.setattr(settings, "runtime_profile", "development")
    monkeypatch.setattr(settings, "repository", "memory")
    monkeypatch.setattr(settings, "workflow_artifact_root", "")
    knowledge._knowledge_storage.cache_clear()
    knowledge._ingestion_pipeline.cache_clear()

    assert isinstance(knowledge._knowledge_storage(), MemoryFileStorage)
    knowledge._knowledge_storage.cache_clear()
    knowledge._ingestion_pipeline.cache_clear()
