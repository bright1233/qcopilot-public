"""Composition boundary for the knowledge API runtime.

The API router should orchestrate requests and shape response contracts.  It
must not construct SQLAlchemy engines, storage backends, ingestion pipelines,
or Celery clients itself.  This runtime keeps those resources lazy and makes
the settings dependency explicit so tests and workers can build isolated
instances without mutating process-global configuration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import build_engine
from app.platform.jobs.worker import CeleryJobClient, WorkerConfig
from app.rag.engine import KnowledgeRAGEngine
from app.rag.ingestion.pipeline import KnowledgeIngestionPipeline
from app.rag.storage import LocalFileStorage, MemoryFileStorage


class KnowledgeRuntime:
    """Lazily compose infrastructure used by knowledge application services."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._engine_instance: Any | None = None
        self._session_factory_instance: Any | None = None
        self._storage_instance: Any | None = None
        self._ingestion_pipeline_instance: KnowledgeIngestionPipeline | None = None
        self._rag_engine_instance: KnowledgeRAGEngine | None = None
        self._queue_client_instance: CeleryJobClient | None = None

    def engine(self):
        if self._engine_instance is None:
            self._engine_instance = build_engine(self.settings.stage4_database_url)
        return self._engine_instance

    def session_factory(self):
        if self._session_factory_instance is None:
            self._session_factory_instance = sessionmaker(
                bind=self.engine(),
                autoflush=False,
                autocommit=False,
                expire_on_commit=False,
            )
        return self._session_factory_instance

    def storage(self):
        if self._storage_instance is not None:
            return self._storage_instance
        if self.settings.is_production_runtime:
            root = self.settings.knowledge_storage_root
            if not root and self.settings.workflow_artifact_root:
                root = str(Path(self.settings.workflow_artifact_root) / "knowledge-files")
            if not root:
                raise RuntimeError(
                    "production knowledge storage root is not configured; "
                    "set QCOPILOT_KNOWLEDGE_STORAGE_ROOT or QCOPILOT_ARTIFACT_ROOT"
                )
            self._storage_instance = LocalFileStorage(Path(root))
        else:
            self._storage_instance = MemoryFileStorage()
        return self._storage_instance

    def ingestion_pipeline(self) -> KnowledgeIngestionPipeline:
        if self._ingestion_pipeline_instance is None:
            self._ingestion_pipeline_instance = KnowledgeIngestionPipeline(
                self.engine(), self.storage(), settings=self.settings
            )
        return self._ingestion_pipeline_instance

    def rag_engine(self) -> KnowledgeRAGEngine:
        if self._rag_engine_instance is None:
            self._rag_engine_instance = KnowledgeRAGEngine(
                engine=self.engine(), settings=self.settings
            )
        return self._rag_engine_instance

    def queue_client(self) -> CeleryJobClient:
        if self._queue_client_instance is None:
            self._queue_client_instance = CeleryJobClient(
                WorkerConfig(
                    broker_url=self.settings.celery_broker_url,
                    default_queue=self.settings.celery_default_queue,
                )
            )
        return self._queue_client_instance

    def session(self):
        if self.settings.is_production_runtime and self.settings.repository.lower() != "postgres":
            raise RuntimeError("production knowledge service requires PostgreSQL")
        return self.session_factory()()

    def clear(self) -> None:
        """Drop lazy resources for tests and controlled configuration reloads."""

        if self._engine_instance is not None:
            dispose = getattr(self._engine_instance, "dispose", None)
            if callable(dispose):
                dispose()
        self._engine_instance = None
        self._session_factory_instance = None
        self._storage_instance = None
        self._ingestion_pipeline_instance = None
        self._rag_engine_instance = None
        self._queue_client_instance = None


knowledge_runtime = KnowledgeRuntime()

__all__ = ["KnowledgeRuntime", "knowledge_runtime"]
