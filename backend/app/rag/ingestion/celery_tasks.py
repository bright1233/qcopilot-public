"""Background tasks for the visual knowledge ingestion pipeline.

The API creates the candidate document/version/run and stores the source file
before dispatching.  The worker therefore only receives durable identifiers
and a definition snapshot; a broker retry cannot create a second document or
publish a different pipeline configuration.
"""

from __future__ import annotations

import asyncio
import importlib.util
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.db.session import build_engine
from app.platform.jobs.celery_app import celery_app
from app.rag.ingestion.pipeline import KnowledgeIngestionPipeline, PreparedIngestion
from app.rag.storage import LocalFileStorage, MemoryFileStorage


def _module_available(module_name: str) -> bool:
    """Return whether an optional parser module is importable in this worker."""

    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        # A partially installed namespace package can make find_spec raise;
        # treat that the same as an unavailable optional parser.
        return False


def _parser_capabilities() -> dict[str, bool]:
    """Describe parser capabilities without importing heavyweight runtimes."""

    pymupdf = _module_available("fitz")
    docling = _module_available("docling.document_converter")
    return {
        "pymupdf": pymupdf,
        "docling": docling,
        # MinerU JSON/Markdown is an accepted, dependency-free upload format;
        # raw PDF OCR still requires an externally configured runner.
        "mineru_prepared_output": True,
        "raw_pdf_parser": pymupdf or docling,
    }


def _engine(config: Settings | None = None):
    runtime_settings = config or get_settings()
    return build_engine(runtime_settings.stage4_database_url, settings=runtime_settings)


def _storage(config: Settings | None = None):
    runtime_settings = config or get_settings()
    if runtime_settings.is_production_runtime:
        root = runtime_settings.knowledge_storage_root
        if not root and runtime_settings.workflow_artifact_root:
            root = str(Path(runtime_settings.workflow_artifact_root) / "knowledge-files")
        if not root:
            raise RuntimeError(
                "production knowledge storage root is not configured; "
                "set QCOPILOT_KNOWLEDGE_STORAGE_ROOT or QCOPILOT_ARTIFACT_ROOT"
            )
        return LocalFileStorage(Path(root))
    return MemoryFileStorage()


@celery_app.task(name="qcopilot.knowledge.health")
def knowledge_health_task() -> dict[str, Any]:
    """Verify that the asynchronous knowledge pipeline has a live route."""

    runtime_settings = get_settings()
    with _engine(runtime_settings).connect() as connection:
        connection.execute(text("select 1"))
    parser_capabilities = _parser_capabilities()
    return {
        "worker_name": socket.gethostname(),
        "queue": runtime_settings.celery_knowledge_queue,
        "postgres": True,
        "pipeline": True,
        "parser_capabilities": parser_capabilities,
        "runtime": "knowledge-postgres-celery",
    }


def _prepared_from_payload(payload: dict[str, Any], pipeline: KnowledgeIngestionPipeline):
    file_id = str(payload["file_id"])
    try:
        content = pipeline.storage.get(file_id)
    except FileNotFoundError:
        # Return an envelope so the task can persist a terminal failure on the
        # already-created run instead of leaving it permanently queued.
        content = b""
    return PreparedIngestion(
        knowledge_base_id=str(payload["knowledge_base_id"]),
        project_id=str(payload["project_id"]),
        document_id=str(payload["document_id"]),
        version_id=str(payload["version_id"]),
        run_id=str(payload["run_id"]),
        version=str(payload["version"]),
        file_id=file_id,
        file_name=str(payload["file_name"]),
        extension=str(payload["extension"]),
        mime_type=payload.get("mime_type"),
        file_size=int(payload.get("file_size", len(content))),
        file_hash=str(payload.get("file_hash", "")),
        title=str(payload.get("title") or payload["file_name"]),
        content=content,
        pipeline_definition=payload.get("pipeline_definition") or None,
        review_before_index=bool(payload.get("review_before_index", False)),
    )


@celery_app.task(
    bind=True,
    name="qcopilot.knowledge.ingest",
    acks_late=True,
    track_started=True,
)
def ingest_knowledge_task(task: Any, payload: dict[str, Any]) -> dict[str, Any]:
    """Execute one durable candidate run and return its final state."""
    runtime_settings = get_settings()
    pipeline = KnowledgeIngestionPipeline(
        _engine(runtime_settings), _storage(runtime_settings), settings=runtime_settings
    )
    prepared = None
    try:
        prepared = _prepared_from_payload(payload, pipeline)
        if not prepared.content:
            raise FileNotFoundError(
                f"knowledge source file is empty or unavailable: {prepared.file_id}"
            )
        result = asyncio.run(pipeline.execute_prepared(prepared))
        return result.model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001 - the run itself records failure
        if prepared is not None:
            pipeline._fail(  # noqa: SLF001 - failure transition is owned by pipeline
                prepared.document_id,
                prepared.version_id,
                prepared.run_id,
                str(exc),
                datetime.now(UTC),
            )
            return {
                "document_id": prepared.document_id,
                "knowledge_base_id": prepared.knowledge_base_id,
                "knowledge_version_id": prepared.version_id,
                "pipeline_run_id": prepared.run_id,
                "status": "failed",
                "error": str(exc),
            }
        raise


@celery_app.task(
    bind=True,
    name="qcopilot.knowledge.continue_review",
    acks_late=True,
    track_started=True,
)
def continue_review_task(
    task: Any,
    *,
    knowledge_base_id: str,
    document_id: str,
) -> dict[str, Any]:
    """Resume vector/index work after human chunk review."""
    runtime_settings = get_settings()
    pipeline = KnowledgeIngestionPipeline(
        _engine(runtime_settings), _storage(runtime_settings), settings=runtime_settings
    )
    result = asyncio.run(
        pipeline.continue_after_review(
            knowledge_base_id=knowledge_base_id,
            document_id=document_id,
        )
    )
    return result.model_dump(mode="json")


__all__ = ["continue_review_task", "ingest_knowledge_task"]
