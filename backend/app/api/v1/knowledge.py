# ruff: noqa: E501, F401
from __future__ import annotations

import base64
import binascii
import hashlib
import ipaddress
import socket
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import httpx
from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.exceptions import (
    AppError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ServiceUnavailableError,
)
from app.core.response import ApiEnvelope, PageData, success
from app.core.security import (
    has_global_project_read_access,
    has_project_access,
    has_project_read_access,
)
from app.db.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDatasetMember,
    KnowledgeDocument,
    KnowledgeDocumentMetadata,
    KnowledgeMetadataField,
    KnowledgePipelineRun,
    KnowledgeTag,
    KnowledgeTagBinding,
    KnowledgeVersion,
)
from app.knowledge.runtime import knowledge_runtime
from app.platform.jobs.worker import CeleryJobClient
from app.rag.engine import KnowledgeRAGEngine, RagSearchRequest
from app.rag.ingestion.pipeline import (
    IngestionResult,
    KnowledgeIngestionPipeline,
    PreparedIngestion,
)
from app.rag.ingestion.pipeline_definition import (
    default_pipeline_definition,
    node_registry,
    validate_pipeline_definition,
)
from app.rag.retrieval.permissions import PermissionContext
from app.repositories.factory import governance_repository
from app.repositories.mock import mock_repository
from app.schemas.knowledge import (
    KnowledgeBaseCreate,
    KnowledgeBasePatch,
    KnowledgeBuildRequest,
    KnowledgeChunkRead,
    KnowledgeChunksData,
    KnowledgeDatasetMemberCreate,
    KnowledgeDatasetMemberRead,
    KnowledgeDocumentPatch,
    KnowledgeDocumentUpload,
    KnowledgeDocumentUrlCreate,
    KnowledgeMetadataFieldCreate,
    KnowledgeMetadataFieldPatch,
    KnowledgeMetadataValuePatch,
    KnowledgePipelineDefinition,
    KnowledgePipelineDefinitionUpdate,
    KnowledgePipelinePreviewRequest,
    KnowledgePipelineRunRead,
    KnowledgePublishRequest,
    KnowledgeRetrievalStage,
    KnowledgeRetrievalTestRequest,
    KnowledgeRetrievalTestResponse,
    KnowledgeSegmentBatchPatch,
    KnowledgeSegmentCreate,
    KnowledgeSegmentMerge,
    KnowledgeSegmentPatch,
    KnowledgeSegmentSplit,
    KnowledgeTagCreate,
)
from app.schemas.models import (
    KnowledgeBaseRead,
    KnowledgeDocumentRead,
    KnowledgeDocumentsData,
    KnowledgeListData,
)

router = APIRouter()


def _engine():
    return knowledge_runtime.engine()


def _session_factory():
    return knowledge_runtime.session_factory()


def _knowledge_storage():
    return knowledge_runtime.storage()


def _ingestion_pipeline() -> KnowledgeIngestionPipeline:
    return knowledge_runtime.ingestion_pipeline()


# Preserve the old ``@lru_cache`` test/plugin control surface while the
# underlying resources now belong to KnowledgeRuntime.
_knowledge_storage.cache_clear = knowledge_runtime.clear
_ingestion_pipeline.cache_clear = knowledge_runtime.clear


def _prepared_payload(prepared: PreparedIngestion) -> dict[str, Any]:
    return {
        "knowledge_base_id": prepared.knowledge_base_id,
        "project_id": prepared.project_id,
        "document_id": prepared.document_id,
        "version_id": prepared.version_id,
        "run_id": prepared.run_id,
        "version": prepared.version,
        "file_id": prepared.file_id,
        "file_name": prepared.file_name,
        "extension": prepared.extension,
        "mime_type": prepared.mime_type,
        "file_size": prepared.file_size,
        "file_hash": prepared.file_hash,
        "title": prepared.title,
        "review_before_index": prepared.review_before_index,
        "pipeline_definition": prepared.pipeline_definition or {},
    }


def _queue_client() -> CeleryJobClient:
    return knowledge_runtime.queue_client()


def _queue_prepared(prepared: PreparedIngestion) -> str:
    pipeline = _ingestion_pipeline()
    # Persist queued before publishing so a worker cannot finish and then be
    # overwritten by a late state transition from the API process.
    pipeline.mark_queued(prepared)
    try:
        task_id = _queue_client().send_task(
            "qcopilot.knowledge.ingest",
            kwargs={"payload": _prepared_payload(prepared)},
            queue=knowledge_runtime.settings.celery_knowledge_queue,
            task_id=prepared.run_id,
        )
        pipeline.set_task_id(prepared.run_id, task_id)
        return task_id
    except Exception as exc:  # noqa: BLE001 - normalize broker failures for API clients
        pipeline.mark_dispatch_failed(prepared.run_id, str(exc))
        raise ServiceUnavailableError(
            "knowledge ingestion worker is unavailable",
            {"run_id": prepared.run_id, "queue": knowledge_runtime.settings.celery_knowledge_queue},
        ) from exc


def _queue_review(knowledge_base_id: str, document_id: str) -> str:
    try:
        return _queue_client().send_task(
            "qcopilot.knowledge.continue_review",
            kwargs={
                "knowledge_base_id": knowledge_base_id,
                "document_id": document_id,
            },
            queue=knowledge_runtime.settings.celery_knowledge_queue,
            task_id=f"review_{document_id}",
        )
    except Exception as exc:  # noqa: BLE001
        raise ServiceUnavailableError(
            "knowledge review worker is unavailable",
            {"document_id": document_id, "queue": knowledge_runtime.settings.celery_knowledge_queue},
        ) from exc


def _rag_engine() -> KnowledgeRAGEngine:
    return knowledge_runtime.rag_engine()


def _session():
    try:
        return knowledge_runtime.session()
    except RuntimeError as exc:
        raise ServiceUnavailableError(
            "production knowledge service requires PostgreSQL",
            {"repository": knowledge_runtime.settings.repository},
        ) from exc


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _configured_embedding_model() -> str:
    return (
        knowledge_runtime.settings.qwen_embedding_model
        if knowledge_runtime.settings.embedding_provider.lower() == "qwen"
        else knowledge_runtime.settings.embedding_model
    )


def _is_placeholder_figure_chunk(row: KnowledgeChunk) -> bool:
    """Exclude image references that have no OCR text or human caption."""
    if row.chunk_type != "figure_caption_chunk":
        return False
    content = (row.content or "").strip()
    figure_ref = str((row.metadata_json or {}).get("figure_ref") or "").strip()
    return not content or (figure_ref and content == figure_ref)


def _indexable_chunk_condition():
    figure_ref = func.trim(
        func.coalesce(KnowledgeChunk.metadata_json["figure_ref"].as_string(), "")
    )
    content = func.trim(func.coalesce(KnowledgeChunk.content, ""))
    return (KnowledgeChunk.chunk_type != "figure_caption_chunk") | (
        (content != "") & (content != figure_ref)
    )


def _base_payload(session, row: KnowledgeBase) -> dict[str, Any]:
    documents = int(
        session.scalar(
            select(func.count(KnowledgeDocument.id)).where(
                KnowledgeDocument.knowledge_base_id == row.id,
                KnowledgeDocument.status != "disabled",
            )
        )
        or 0
    )
    chunks = int(
        session.scalar(
            select(func.count(KnowledgeChunk.id))
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(
                KnowledgeChunk.knowledge_base_id == row.id,
                KnowledgeChunk.embedding_status == "ready",
                KnowledgeChunk.enabled.is_(True),
                KnowledgeDocument.enabled.is_(True),
                KnowledgeDocument.archived.is_(False),
                _indexable_chunk_condition(),
            )
        )
        or 0
    )
    size = int(
        session.scalar(
            select(func.coalesce(func.sum(KnowledgeDocument.file_size), 0)).where(
                KnowledgeDocument.knowledge_base_id == row.id,
                KnowledgeDocument.status != "disabled",
                KnowledgeDocument.archived.is_(False),
            )
        )
        or 0
    )
    latest_version = session.scalar(
        select(KnowledgeVersion)
        .where(KnowledgeVersion.knowledge_base_id == row.id)
        .order_by(KnowledgeVersion.created_at.desc())
        .limit(1)
    )
    retrieval_config = row.retrieval_config_json or {}
    degraded_reason = retrieval_config.get("degraded_reason")
    return {
        "id": row.id,
        "project_id": row.project_id,
        "name": row.name,
        "description": row.description or "",
        "provider": row.provider,
        "permission": row.permission,
        "maintainer_id": row.maintainer_id or row.owner_id,
        "indexing_technique": row.indexing_technique,
        "doc_form": row.doc_form,
        "data_source_type": row.data_source_type,
        "pipeline_id": row.pipeline_id,
        "icon_info": row.icon_info_json or {},
        "summary_index_setting": row.summary_index_setting_json or {},
        "built_in_field_enabled": row.built_in_field_enabled,
        "documents": documents,
        "chunks": chunks,
        "embedding_model": row.embedding_model or _configured_embedding_model(),
        "embedding_provider": row.embedding_provider or knowledge_runtime.settings.embedding_provider,
        "embedding_dimension": row.embedding_dimension or knowledge_runtime.settings.embedding_dimension,
        "index_version": latest_version.index_version if latest_version else None,
        "rerank_provider": row.rerank_provider or knowledge_runtime.settings.rerank_provider,
        "rerank_model": row.rerank_model or knowledge_runtime.settings.rerank_model,
        "degraded": bool(retrieval_config.get("degraded", False) or row.status in {"failed", "degraded"}),
        "degraded_reason": degraded_reason,
        "updated_at": row.updated_at.isoformat(),
        "status": row.status,
        "storage": f"{size / (1024**3):.2f} GB",
        "created_at": row.created_at.isoformat(),
        "retrieval_config": retrieval_config,
        "chunk_config": row.chunk_config_json or {},
        "pipeline_config": row.pipeline_config_json or {},
    }


def _document_payload(row: KnowledgeDocument) -> dict[str, Any]:
    display_status = row.display_status or row.status
    if row.archived:
        display_status = "archived"
    elif not row.enabled or row.status == "disabled":
        display_status = "disabled"
    elif row.is_paused:
        display_status = "paused"
    return {
        "id": row.id,
        "name": row.file_name,
        "type": row.file_type,
        "status": row.status,
        "indexing_status": row.status,
        "display_status": display_status,
        "pages": str(row.page_count or "—"),
        "uploaded_at": row.created_at.isoformat(),
        "position": row.position,
        "batch_id": row.batch_id,
        "word_count": row.word_count,
        "token_count": row.token_count,
        "hit_count": row.hit_count,
        "enabled": row.enabled,
        "archived": row.archived,
        "is_paused": row.is_paused,
        "data_source_type": row.data_source_type,
        "data_source_info": row.data_source_info_json or {},
        "error": row.error_message,
    }


def _run_payload(row: KnowledgePipelineRun) -> dict[str, Any]:
    return {
        "id": row.id,
        "document_id": row.document_id,
        "knowledge_version_id": row.knowledge_version_id,
        "pipeline_version": row.pipeline_version,
        "status": row.status,
        "current_stage": row.current_stage,
        "progress": row.progress,
        "metrics": row.metrics_json or {},
        "task_id": (row.parameters_json or {}).get("task_id"),
        "error": row.error_message,
        "started_at": row.started_at.isoformat(),
        "completed_at": _iso(row.completed_at),
    }


def _require_base(session, knowledge_id: str) -> KnowledgeBase:
    row = session.get(KnowledgeBase, knowledge_id)
    if row is None:
        raise NotFoundError("knowledge base not found", {"knowledge_id": knowledge_id})
    return row


def _require_document(session, knowledge_id: str, document_id: str) -> KnowledgeDocument:
    row = session.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.knowledge_base_id == knowledge_id,
        )
    )
    if row is None:
        raise NotFoundError("knowledge document not found", {"document_id": document_id})
    return row


def _segment_payload(row: KnowledgeChunk) -> dict[str, Any]:
    return {
        "id": row.id,
        "document_id": row.document_id,
        "knowledge_base_id": row.knowledge_base_id,
        "knowledge_version_id": row.knowledge_version_id,
        "parent_chunk_id": row.parent_chunk_id,
        "position": row.position,
        "chunk_type": row.chunk_type,
        "content": row.content,
        "answer": row.answer,
        "keywords": row.keywords_json or [],
        "metadata": row.metadata_json or {},
        "token_count": row.token_count,
        "embedding_status": row.embedding_status,
        "fts_status": row.fts_status,
        "enabled": row.enabled,
        "hit_count": row.hit_count,
        "heading_path": row.heading_path or [],
        "page_start": row.page_start,
        "page_end": row.page_end,
        "review_revision": int((row.metadata_json or {}).get("_review_revision", 1)),
    }


def _metadata_field_payload(row: KnowledgeMetadataField) -> dict[str, Any]:
    return {
        "id": row.id,
        "knowledge_base_id": row.knowledge_base_id,
        "name": row.name,
        "field_type": row.field_type,
        "description": row.description,
        "built_in": row.built_in,
        "enabled": row.enabled,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def _tag_payload(row: KnowledgeTag) -> dict[str, Any]:
    return {"id": row.id, "project_id": row.project_id, "name": row.name}


def _member_payload(row: KnowledgeDatasetMember) -> dict[str, Any]:
    return {
        "id": row.id,
        "knowledge_base_id": row.knowledge_base_id,
        "user_id": row.user_id,
        "role": row.role,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def _required_project_id(base: KnowledgeBase) -> str:
    if not base.project_id:
        raise AppError(
            "knowledge base is missing project context",
            code=42200,
            detail={"code": "missing_project_context", "knowledge_id": base.id},
            status_code=422,
        )
    return base.project_id


def _validate_public_url(raw_url: str) -> str:
    parsed = urlparse(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AppError("only public http(s) URLs are supported", detail={"url": raw_url})
    try:
        address = ipaddress.ip_address(socket.gethostbyname(parsed.hostname))
    except (OSError, ValueError) as exc:
        raise AppError("URL host cannot be resolved", detail={"host": parsed.hostname}) from exc
    if not address.is_global:
        raise AppError(
            "private or local URL targets are not allowed", detail={"host": parsed.hostname}
        )
    return raw_url


def _can_access_base(request: Request, base: KnowledgeBase) -> bool:
    user = getattr(request.state, "current_user", None)
    project_id = _required_project_id(base)
    if user and not has_project_read_access(user, project_id):
        return False
    if not user or "*" in set(user.get("permissions", [])):
        return True
    user_id = str(user.get("id", ""))
    if base.permission == "only_me":
        allowed_ids = {str(base.owner_id or ""), str(base.maintainer_id or "")}
        return user_id in allowed_ids
    elif base.permission == "partial_members":
        with _session() as session:
            member = session.scalar(
                select(KnowledgeDatasetMember).where(
                    KnowledgeDatasetMember.knowledge_base_id == base.id,
                    KnowledgeDatasetMember.user_id == user_id,
                )
            )
        return member is not None
    return True


def _ensure_base_access(request: Request, base: KnowledgeBase) -> None:
    project_id = _required_project_id(base)
    if not _can_access_base(request, base):
        user = getattr(request.state, "current_user", None)
        detail = (
            {"project_id": project_id}
            if user and not has_project_read_access(user, project_id)
            else {"knowledge_base_id": base.id}
        )
        raise PermissionDeniedError(detail=detail)


@router.get("", response_model=ApiEnvelope[KnowledgeListData], summary="List knowledge bases")
async def list_knowledge(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    project_id: str | None = None,
    search: str | None = None,
):
    if knowledge_runtime.settings.is_production_runtime and knowledge_runtime.settings.repository.lower() != "postgres":
        raise ServiceUnavailableError(
            "production knowledge service requires PostgreSQL",
            {"repository": knowledge_runtime.settings.repository},
        )
    try:
        with _session() as session:
            statement = select(KnowledgeBase).order_by(KnowledgeBase.updated_at.desc())
            if project_id:
                user = getattr(request.state, "current_user", None)
                if user and not has_project_read_access(user, project_id):
                    raise PermissionDeniedError(detail={"project_id": project_id})
                statement = statement.where(KnowledgeBase.project_id == project_id)
            else:
                user = getattr(request.state, "current_user", None)
                if user and not has_global_project_read_access(user):
                    statement = statement.where(
                        KnowledgeBase.project_id.in_(
                            governance_repository.list_project_ids_for_user(user["id"])
                        )
                    )
            if search:
                statement = statement.where(KnowledgeBase.name.ilike(f"%{search}%"))
            rows = list(session.scalars(statement).all())
            if user and "*" not in set(user.get("permissions", [])):
                rows = [row for row in rows if _can_access_base(request, row)]
            items = (
                [KnowledgeBaseRead.model_validate(_base_payload(session, row)) for row in rows]
                if rows
                else [
                        KnowledgeBaseRead.model_validate(item)
                    for item in mock_repository.list_knowledge(project_id)
                ]
                if knowledge_runtime.settings.repository == "memory"
                else []
            )
    except SQLAlchemyError:
        if knowledge_runtime.settings.repository == "memory":
            items = [
                KnowledgeBaseRead.model_validate(item)
                for item in mock_repository.list_knowledge()
            ]
        else:
            raise
    start = (page - 1) * page_size
    return success(
        request,
        KnowledgeListData(
            items=items[start : start + page_size],
            total=len(items),
            page=page,
            page_size=page_size,
        ),
    )


@router.post("", response_model=ApiEnvelope[KnowledgeBaseRead], summary="Create knowledge base")
async def create_knowledge(payload: KnowledgeBaseCreate, request: Request):
    user = getattr(request.state, "current_user", None)
    if payload.project_id and user and not has_project_access(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    now = datetime.now(UTC)
    row = KnowledgeBase(
        id=f"kb_{uuid4().hex[:16]}",
        name=payload.name,
        description=payload.description,
        scope_type=payload.scope_type,
        project_id=payload.project_id,
        provider=payload.provider,
        permission=payload.permission,
        indexing_technique=payload.indexing_technique,
        doc_form=payload.doc_form,
        data_source_type=payload.data_source_type or "file",
        icon_info_json=payload.icon_info,
        maintainer_id=(user or {}).get("id") if user else None,
        owner_id=(user or {}).get("id") if user else None,
        status="draft",
        embedding_provider=knowledge_runtime.settings.embedding_provider,
        embedding_model=_configured_embedding_model(),
        embedding_dimension=knowledge_runtime.settings.embedding_dimension,
        embedding_version=knowledge_runtime.settings.embedding_version,
        rerank_provider=knowledge_runtime.settings.rerank_provider,
        rerank_model=knowledge_runtime.settings.rerank_model,
        created_at=now,
        updated_at=now,
    )
    with _session() as session:
        session.add(row)
        session.commit()
        value = KnowledgeBaseRead.model_validate(_base_payload(session, row))
    return success(request, value)
@router.patch(
    "/{knowledge_id}",
    response_model=ApiEnvelope[KnowledgeBaseRead],
    summary="Update knowledge base configuration",
)
async def patch_knowledge(knowledge_id: str, payload: KnowledgeBasePatch, request: Request):
    now = datetime.now(UTC)
    with _session() as session:
        row = _require_base(session, knowledge_id)
        _ensure_base_access(request, row)
        values = payload.model_dump(exclude_unset=True)
        if "name" in values:
            row.name = values["name"]
        if "description" in values:
            row.description = values["description"] or ""
        if "retrieval_config" in values:
            row.retrieval_config_json = values["retrieval_config"] or {}
        if "chunk_config" in values:
            row.chunk_config_json = values["chunk_config"] or {}
        if "pipeline_config" in values:
            row.pipeline_config_json = values["pipeline_config"] or {}
        if "provider" in values:
            row.provider = values["provider"] or "internal"
        if "permission" in values:
            row.permission = values["permission"] or "only_me"
        if "maintainer_id" in values:
            row.maintainer_id = values["maintainer_id"]
        if "indexing_technique" in values:
            row.indexing_technique = values["indexing_technique"]
        if "doc_form" in values:
            row.doc_form = values["doc_form"]
        if "data_source_type" in values:
            row.data_source_type = values["data_source_type"]
        if "icon_info" in values:
            row.icon_info_json = values["icon_info"] or {}
        if "summary_index_setting" in values:
            row.summary_index_setting_json = values["summary_index_setting"] or {}
        if "built_in_field_enabled" in values:
            row.built_in_field_enabled = bool(values["built_in_field_enabled"])
        row.updated_at = now
        session.commit()
        session.refresh(row)
        value = KnowledgeBaseRead.model_validate(_base_payload(session, row))
    return success(request, value)


def _pipeline_definition_from_base(row: KnowledgeBase) -> dict[str, Any]:
    config = row.pipeline_config_json or {}
    definition = config.get("definition") if isinstance(config, dict) else None
    if not isinstance(definition, dict) or not definition.get("nodes"):
        return default_pipeline_definition()
    return definition


@router.get("/pipeline-node-types", response_model=ApiEnvelope[list[dict[str, Any]]], summary="List registered knowledge pipeline nodes")
async def list_pipeline_node_types(request: Request):
    return success(request, node_registry())


@router.post("/pipeline-definitions/validate", response_model=ApiEnvelope[dict[str, Any]], summary="Validate a knowledge pipeline definition")
async def validate_pipeline_definition_endpoint(payload: KnowledgePipelineDefinition, request: Request):
    issues = validate_pipeline_definition(payload.model_dump())
    return success(request, {"valid": not issues, "issues": issues})


@router.post(
    "/pipeline-definitions/preview",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Preview a knowledge pipeline node without indexing",
)
async def preview_pipeline_definition(payload: KnowledgePipelinePreviewRequest, request: Request):
    definition = payload.definition.model_dump()
    issues = validate_pipeline_definition(definition)
    if issues:
        raise AppError("pipeline definition is invalid", code=42231, detail={"issues": issues}, status_code=422)
    selected = next((node for node in definition["nodes"] if node.get("id") == payload.node_id), None) if payload.node_id else None
    config = selected.get("config", {}) if selected else {}
    max_tokens = int(config.get("max_tokens", 512)) if isinstance(config, dict) else 512
    sample_tokens = max(1, len(payload.sample_text) // 4)
    return success(
        request,
        {
            "preview_id": f"preview_{uuid4().hex[:16]}",
            "node_id": payload.node_id,
            "node_type": selected.get("type") if selected else "pipeline",
            "sample": payload.sample_text[:500],
            "estimated_tokens": sample_tokens,
            "estimated_chunks": max(1, (sample_tokens + max_tokens - 1) // max_tokens),
            "config": config,
            "index_written": False,
            "expires_in_seconds": 900,
        },
        message="preview generated; no published index was changed",
    )


@router.get("/{knowledge_id}/pipeline-definition", response_model=ApiEnvelope[KnowledgePipelineDefinition], summary="Get knowledge pipeline draft")
async def get_pipeline_definition(knowledge_id: str, request: Request):
    with _session() as session:
        row = _require_base(session, knowledge_id)
        _ensure_base_access(request, row)
        definition = KnowledgePipelineDefinition.model_validate(_pipeline_definition_from_base(row))
    return success(request, definition)


@router.put("/{knowledge_id}/pipeline-definition", response_model=ApiEnvelope[KnowledgePipelineDefinition], summary="Save knowledge pipeline draft")
async def save_pipeline_definition(knowledge_id: str, payload: KnowledgePipelineDefinitionUpdate, request: Request):
    incoming = payload.definition.model_dump()
    issues = validate_pipeline_definition(incoming)
    if issues:
        raise AppError("pipeline definition is invalid", code=42231, detail={"issues": issues}, status_code=422)
    now = datetime.now(UTC)
    with _session() as session:
        row = _require_base(session, knowledge_id)
        _ensure_base_access(request, row)
        current = _pipeline_definition_from_base(row)
        current_revision = int(current.get("revision", 1))
        if payload.expected_revision is not None and payload.expected_revision != current_revision:
            raise ConflictError("pipeline draft revision conflict", {"expected_revision": payload.expected_revision, "actual_revision": current_revision})
        incoming["revision"] = current_revision + 1
        incoming["status"] = "draft"
        existing_config = row.pipeline_config_json if isinstance(row.pipeline_config_json, dict) else {}
        row.pipeline_config_json = {**existing_config, "definition": incoming, "revision": incoming["revision"]}
        row.updated_at = now
        session.commit()
    return success(request, KnowledgePipelineDefinition.model_validate(incoming), message="pipeline draft saved")


@router.delete(
    "/{knowledge_id}",
    response_model=ApiEnvelope[KnowledgeBaseRead],
    summary="Disable knowledge base",
)
async def disable_knowledge(knowledge_id: str, request: Request):
    now = datetime.now(UTC)
    with _session() as session:
        row = _require_base(session, knowledge_id)
        _ensure_base_access(request, row)
        row.status = "disabled"
        row.updated_at = now
        session.commit()
        session.refresh(row)
        value = KnowledgeBaseRead.model_validate(_base_payload(session, row))
    return success(request, value, message="knowledge base disabled")


@router.get(
    "/{knowledge_id}",
    response_model=ApiEnvelope[KnowledgeBaseRead],
    summary="Get knowledge base detail",
)
async def get_knowledge(knowledge_id: str, request: Request):
    try:
        with _session() as session:
            row = session.get(KnowledgeBase, knowledge_id)
            if row:
                _ensure_base_access(request, row)
                return success(
                    request, KnowledgeBaseRead.model_validate(_base_payload(session, row))
                )
    except SQLAlchemyError:
        pass
    if knowledge_runtime.settings.repository != "memory":
        raise NotFoundError("knowledge base not found", {"knowledge_id": knowledge_id})
    item = mock_repository.get_knowledge(knowledge_id)
    if not item:
        raise NotFoundError("knowledge base not found", {"knowledge_id": knowledge_id})
    return success(request, KnowledgeBaseRead.model_validate(item))




@router.get(
    "/{knowledge_id}/members",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="List knowledge base members",
)
async def list_knowledge_members(knowledge_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        rows = list(
            session.scalars(
                select(KnowledgeDatasetMember)
                .where(KnowledgeDatasetMember.knowledge_base_id == knowledge_id)
                .order_by(KnowledgeDatasetMember.created_at)
            ).all()
        )
    return success(request, {"items": [_member_payload(row) for row in rows], "total": len(rows)})


@router.post(
    "/{knowledge_id}/members",
    response_model=ApiEnvelope[KnowledgeDatasetMemberRead],
    summary="Add a knowledge base member",
)
async def add_knowledge_member(
    knowledge_id: str,
    payload: KnowledgeDatasetMemberCreate,
    request: Request,
):
    now = datetime.now(UTC)
    if payload.role not in {"viewer", "editor", "admin"}:
        raise AppError("unsupported knowledge member role", detail={"role": payload.role})
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = session.scalar(
            select(KnowledgeDatasetMember).where(
                KnowledgeDatasetMember.knowledge_base_id == knowledge_id,
                KnowledgeDatasetMember.user_id == payload.user_id,
            )
        )
        if row is None:
            row = KnowledgeDatasetMember(
                id=f"member_{uuid4().hex[:20]}",
                knowledge_base_id=knowledge_id,
                user_id=payload.user_id,
                role=payload.role,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
        else:
            row.role = payload.role
            row.updated_at = now
        session.commit()
        session.refresh(row)
        return success(request, KnowledgeDatasetMemberRead.model_validate(_member_payload(row)))


@router.delete(
    "/{knowledge_id}/members/{user_id}",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Remove a knowledge base member",
)
async def remove_knowledge_member(knowledge_id: str, user_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = session.scalar(
            select(KnowledgeDatasetMember).where(
                KnowledgeDatasetMember.knowledge_base_id == knowledge_id,
                KnowledgeDatasetMember.user_id == user_id,
            )
        )
        if row is None:
            raise NotFoundError("knowledge base member not found", {"user_id": user_id})
        session.delete(row)
        session.commit()
    return success(
        request,
        {"knowledge_base_id": knowledge_id, "user_id": user_id, "deleted": True},
    )


@router.get(
    "/{knowledge_id}/tags",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="List knowledge tags",
)
async def list_knowledge_tags(knowledge_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        rows = list(
            session.scalars(
                select(KnowledgeTag)
                .join(KnowledgeTagBinding, KnowledgeTagBinding.tag_id == KnowledgeTag.id)
                .where(KnowledgeTagBinding.knowledge_base_id == knowledge_id)
                .order_by(KnowledgeTag.name)
            ).all()
        )
    return success(request, {"items": [_tag_payload(row) for row in rows], "total": len(rows)})


@router.post(
    "/{knowledge_id}/tags",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Create and bind a knowledge tag",
)
async def create_knowledge_tag(
    knowledge_id: str,
    payload: KnowledgeTagCreate,
    request: Request,
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        project_id = _required_project_id(base)
        row = session.scalar(
            select(KnowledgeTag).where(
                KnowledgeTag.project_id == project_id,
                KnowledgeTag.name == payload.name,
            )
        )
        if row is None:
            row = KnowledgeTag(
                id=f"tag_{uuid4().hex[:20]}",
                project_id=project_id,
                name=payload.name,
                created_at=datetime.now(UTC),
            )
            session.add(row)
            session.flush()
        binding = session.scalar(
            select(KnowledgeTagBinding).where(
                KnowledgeTagBinding.knowledge_base_id == knowledge_id,
                KnowledgeTagBinding.tag_id == row.id,
            )
        )
        if binding is None:
            session.add(
                KnowledgeTagBinding(
                    id=f"tagbind_{uuid4().hex[:18]}",
                    knowledge_base_id=knowledge_id,
                    tag_id=row.id,
                )
            )
        session.commit()
        session.refresh(row)
        return success(request, _tag_payload(row))


@router.post(
    "/{knowledge_id}/retrieval-test",
    response_model=ApiEnvelope[KnowledgeRetrievalTestResponse],
    summary="Run grounded retrieval test",
)
async def retrieval_test(
    knowledge_id: str,
    payload: KnowledgeRetrievalTestRequest,
    request: Request,
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        project_id = _required_project_id(base)
    output = await _rag_engine().search(
        RagSearchRequest(
            project_id=project_id,
            query=payload.query,
            knowledge_base_ids=payload.knowledge_base_ids or [knowledge_id],
            metadata_filters=payload.metadata_filters,
            top_k=payload.top_k,
            search_method=payload.search_method,
            reranking_enable=payload.reranking_enable,
            score_threshold_enabled=payload.score_threshold_enabled,
            score_threshold=payload.score_threshold,
        ),
        permission=PermissionContext(
            user_id="knowledge-ui",
            project_id=project_id,
            allowed_knowledge_bases=[knowledge_id],
        ),
    )
    summary = output.retrieval_summary
    stages = [
        KnowledgeRetrievalStage(name=name, count=int(summary.get(key, 0)))
        for name, key in (
            ("Vector Results", "vector_count"),
            ("Lexical Results", "lexical_count"),
            ("Fusion", "fusion_count"),
            ("Rerank", "rerank_count"),
            ("Final Evidence", "evidence_count"),
        )
    ]
    return success(
        request,
        KnowledgeRetrievalTestResponse(
            query=output.query,
            stages=stages,
            evidences=output.evidences,
            citations=output.citations,
            answer=output.answer,
            warnings=output.warnings,
            latency_ms=output.latency_ms,
        ),
    )


@router.post(
    "/{knowledge_id}/publish",
    response_model=ApiEnvelope[KnowledgeBaseRead],
    summary="Publish a knowledge version",
)
async def publish_knowledge(
    knowledge_id: str,
    payload: KnowledgePublishRequest,
    request: Request,
):
    now = datetime.now(UTC)
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        statement = (
            select(KnowledgeVersion)
            .where(KnowledgeVersion.knowledge_base_id == knowledge_id)
            .order_by(KnowledgeVersion.created_at.desc())
        )
        if payload.version:
            statement = statement.where(KnowledgeVersion.version == payload.version)
        version = session.scalar(statement)
        if version is None:
            raise NotFoundError("knowledge version not found", {"version": payload.version})
        session.query(KnowledgeVersion).filter(
            KnowledgeVersion.knowledge_base_id == knowledge_id,
            KnowledgeVersion.status == "published",
        ).update({KnowledgeVersion.status: "ready"})
        version.status = "published"
        version.published_at = now
        base.status = "ready"
        base.published_version = version.version
        base.updated_at = now
        session.commit()
        value = KnowledgeBaseRead.model_validate(_base_payload(session, base))
    return success(request, value)


# Domain routes live in dedicated modules while retaining the historical
# router import path and all existing /knowledge and /datasets contracts.
from .knowledge_documents import router as documents_router  # noqa: E402
from .knowledge_segments import router as segments_router  # noqa: E402

router.include_router(documents_router)
router.include_router(segments_router)
