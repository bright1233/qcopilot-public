# ruff: noqa: E501, F403, F405, I001

"""Chunk, segment, and metadata routes for the Knowledge domain."""

from __future__ import annotations

from fastapi import APIRouter

from .knowledge import *  # noqa: F403,F401 - compatibility with shared API contracts
from .knowledge import (
    _document_payload,
    _ensure_base_access,
    _ingestion_pipeline,
    _indexable_chunk_condition,
    _is_placeholder_figure_chunk,
    _metadata_field_payload,
    _queue_review,
    _require_base,
    _require_document,
    _segment_payload,
    _session,
)

router = APIRouter()
@router.get(
    "/{knowledge_id}/chunks",
    response_model=ApiEnvelope[KnowledgeChunksData],
    summary="List knowledge chunks",
)
async def list_chunks(
    knowledge_id: str,
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    document_id: str | None = None,
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        statement = select(KnowledgeChunk).where(
            KnowledgeChunk.knowledge_base_id == base.id,
            _indexable_chunk_condition(),
        )
        if document_id:
            statement = statement.where(KnowledgeChunk.document_id == document_id)
        rows = [
            row
            for row in session.scalars(statement.order_by(KnowledgeChunk.created_at.desc())).all()
            if not _is_placeholder_figure_chunk(row)
        ]
    values = [
        KnowledgeChunkRead.model_validate(
            {
                "id": row.id,
                "document_id": row.document_id,
                "knowledge_version_id": row.knowledge_version_id,
                "parent_chunk_id": row.parent_chunk_id,
                "chunk_type": row.chunk_type,
                "heading_path": row.heading_path or [],
                "page_start": row.page_start,
                "page_end": row.page_end,
                "content": row.content,
                "metadata": row.metadata_json or {},
                "token_count": row.token_count,
                "embedding_status": row.embedding_status,
                "fts_status": row.fts_status,
                "position": row.position,
                "answer": row.answer,
                "keywords": row.keywords_json or [],
                "enabled": row.enabled,
                "hit_count": row.hit_count,
            }
        )
        for row in rows
    ]
    start = (page - 1) * page_size
    return success(
        request,
        KnowledgeChunksData(
            items=values[start : start + page_size],
            total=len(values),
            page=page,
            page_size=page_size,
        ),
    )


@router.get(
    "/{knowledge_id}/documents/{document_id}/segments",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="List document segments",
)
async def list_document_segments(
    knowledge_id: str,
    document_id: str,
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    enabled: bool | None = None,
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        statement = select(KnowledgeChunk).where(KnowledgeChunk.document_id == document_id)
        if enabled is not None:
            statement = statement.where(KnowledgeChunk.enabled == enabled)
        rows = list(
            session.scalars(
                statement.order_by(KnowledgeChunk.position, KnowledgeChunk.created_at)
            ).all()
        )
    start = (page - 1) * page_size
    return success(
        request,
        {
            "items": [_segment_payload(row) for row in rows[start : start + page_size]],
            "total": len(rows),
            "page": page,
            "page_size": page_size,
        },
    )


@router.get(
    "/{knowledge_id}/documents/{document_id}/chunks/review",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Get chunk review snapshot",
)
async def get_chunk_review_snapshot(
    knowledge_id: str,
    document_id: str,
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=200),
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        document = _require_document(session, knowledge_id, document_id)
        rows = list(
            session.scalars(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.document_id == document_id)
                .order_by(KnowledgeChunk.position, KnowledgeChunk.created_at)
            ).all()
        )
        run = session.scalar(
            select(KnowledgePipelineRun)
            .where(KnowledgePipelineRun.document_id == document_id)
            .order_by(KnowledgePipelineRun.started_at.desc())
        )
        document_status = document.display_status or document.status
        run_id = run.id if run else None
    start = (page - 1) * page_size
    enabled = [row for row in rows if row.enabled]
    return success(
        request,
        {
            "document_id": document_id,
            "status": document_status,
            "run_id": run_id,
            "items": [_segment_payload(row) for row in rows[start : start + page_size]],
            "total": len(rows),
            "page": page,
            "page_size": page_size,
            "summary": {
                "enabled": len(enabled),
                "disabled": len(rows) - len(enabled),
                "pending_index": sum(row.embedding_status != "ready" for row in enabled),
                "empty": sum(not (row.content or "").strip() for row in rows),
            },
        },
    )


@router.post(
    "/{knowledge_id}/documents/{document_id}/segments",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Create a document segment",
)
async def create_document_segment(
    knowledge_id: str,
    document_id: str,
    payload: KnowledgeSegmentCreate,
    request: Request,
):
    now = datetime.now(UTC)
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        position = int(
            session.scalar(
                select(func.coalesce(func.max(KnowledgeChunk.position), 0)).where(
                    KnowledgeChunk.document_id == document_id
                )
            )
            or 0
        ) + 1
        row = KnowledgeChunk(
            id=f"seg_{uuid4().hex[:20]}",
            knowledge_base_id=knowledge_id,
            document_id=document_id,
            parent_chunk_id=payload.parent_chunk_id,
            position=position,
            chunk_type="text_chunk",
            content=payload.content,
            contextualized_content=payload.content,
            token_count=max(1, len(payload.content) // 4),
            metadata_json={**payload.metadata, "_review_revision": 1},
            answer=payload.answer,
            keywords_json=payload.keywords,
            enabled=payload.enabled,
            embedding_status="pending",
            fts_status="pending",
            content_hash=str(uuid4().hex),
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return success(request, _segment_payload(row))


@router.patch(
    "/{knowledge_id}/documents/{document_id}/segments/{segment_id}",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Update a document segment",
)
async def patch_document_segment(
    knowledge_id: str,
    document_id: str,
    segment_id: str,
    payload: KnowledgeSegmentPatch,
    request: Request,
):
    now = datetime.now(UTC)
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        row = session.scalar(
            select(KnowledgeChunk).where(
                KnowledgeChunk.id == segment_id,
                KnowledgeChunk.document_id == document_id,
                KnowledgeChunk.knowledge_base_id == knowledge_id,
            )
        )
        if row is None:
            raise NotFoundError("knowledge segment not found", {"segment_id": segment_id})
        values = payload.model_dump(exclude_unset=True)
        current_revision = int((row.metadata_json or {}).get("_review_revision", 1))
        expected_revision = values.pop("expected_revision", None)
        if expected_revision is not None and expected_revision != current_revision:
            raise ConflictError(
                "segment revision conflict",
                {"segment_id": segment_id, "expected_revision": expected_revision, "actual_revision": current_revision},
            )
        if "content" in values:
            row.content = values["content"]
            row.contextualized_content = values["content"]
            row.token_count = max(1, len(values["content"]) // 4)
            row.embedding_status = "pending"
            row.fts_status = "pending"
            # Never leave an old vector/FTS payload attached to edited text.
            row.embedding = None
            row.embedding_v2 = None
            row.fts_document = None
            row.content_hash = hashlib.sha256(values["content"].encode("utf-8")).hexdigest()
        if "answer" in values:
            row.answer = values["answer"]
        if "keywords" in values:
            row.keywords_json = values["keywords"] or []
        if "enabled" in values:
            row.enabled = bool(values["enabled"])
        if "metadata" in values:
            row.metadata_json = values["metadata"] or {}
        if "heading_path" in values:
            row.heading_path = values["heading_path"] or []
        metadata = dict(row.metadata_json or {})
        metadata["_review_revision"] = current_revision + 1
        row.metadata_json = metadata
        row.updated_at = now
        session.commit()
        session.refresh(row)
        return success(request, _segment_payload(row))


@router.post(
    "/{knowledge_id}/documents/{document_id}/segments/batch",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Batch enable or disable reviewed segments",
)
async def batch_patch_document_segments(
    knowledge_id: str,
    document_id: str,
    payload: KnowledgeSegmentBatchPatch,
    request: Request,
):
    now = datetime.now(UTC)
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        rows = list(session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.id.in_(payload.segment_ids), KnowledgeChunk.document_id == document_id, KnowledgeChunk.knowledge_base_id == knowledge_id)).all())
        if len(rows) != len(set(payload.segment_ids)):
            raise NotFoundError("one or more knowledge segments not found", {"segment_ids": payload.segment_ids})
        for row in rows:
            current_revision = int((row.metadata_json or {}).get("_review_revision", 1))
            expected = payload.expected_revisions.get(row.id)
            if expected is not None and expected != current_revision:
                raise ConflictError("segment revision conflict", {"segment_id": row.id, "expected_revision": expected, "actual_revision": current_revision})
            metadata = dict(row.metadata_json or {})
            metadata["_review_revision"] = current_revision + 1
            row.metadata_json = metadata
            row.enabled = payload.enabled
            row.updated_at = now
        session.commit()
        return success(request, {"items": [_segment_payload(row) for row in rows], "updated": len(rows)})


@router.post(
    "/{knowledge_id}/documents/{document_id}/segments/split",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Split a reviewed segment and retain its audit history",
)
async def split_document_segment(
    knowledge_id: str,
    document_id: str,
    payload: KnowledgeSegmentSplit,
    request: Request,
):
    now = datetime.now(UTC)
    contents = [item.strip() for item in payload.contents if item.strip()]
    if len(contents) < 2:
        raise AppError("split requires at least two non-empty segments", code=42232, status_code=422)
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        original = session.scalar(select(KnowledgeChunk).where(KnowledgeChunk.id == payload.segment_id, KnowledgeChunk.document_id == document_id, KnowledgeChunk.knowledge_base_id == knowledge_id))
        if original is None:
            raise NotFoundError("knowledge segment not found", {"segment_id": payload.segment_id})
        current_revision = int((original.metadata_json or {}).get("_review_revision", 1))
        if payload.expected_revision is not None and payload.expected_revision != current_revision:
            raise ConflictError("segment revision conflict", {"segment_id": original.id, "expected_revision": payload.expected_revision, "actual_revision": current_revision})
        history = list((original.metadata_json or {}).get("_review_history", []))
        history.append({"operation": "split", "at": now.isoformat(), "contents": contents})
        original.enabled = False
        original.embedding_status = "pending"
        original.fts_status = "pending"
        original.embedding = None
        original.embedding_v2 = None
        original.fts_document = None
        original.metadata_json = {**(original.metadata_json or {}), "_review_revision": current_revision + 1, "_review_history": history}
        created: list[KnowledgeChunk] = []
        for offset, content in enumerate(contents, start=1):
            created.append(KnowledgeChunk(id=f"seg_{uuid4().hex[:20]}", knowledge_base_id=knowledge_id, document_id=document_id, parent_chunk_id=original.parent_chunk_id, position=original.position + offset - 1, chunk_type=original.chunk_type, content=content, contextualized_content=content, token_count=max(1, len(content) // 4), heading_path=original.heading_path or [], page_start=original.page_start, page_end=original.page_end, metadata_json={"source_segment_id": original.id, "_review_revision": 1}, answer=original.answer, keywords_json=original.keywords_json or [], enabled=True, embedding_status="pending", fts_status="pending", content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(), created_at=now, updated_at=now))
        session.add_all(created)
        session.commit()
        return success(request, {"operation": "split", "source_segment_id": original.id, "items": [_segment_payload(row) for row in created]})


@router.post(
    "/{knowledge_id}/documents/{document_id}/segments/merge",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Merge reviewed segments and retain their audit history",
)
async def merge_document_segments(
    knowledge_id: str,
    document_id: str,
    payload: KnowledgeSegmentMerge,
    request: Request,
):
    now = datetime.now(UTC)
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        rows = list(session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.id.in_(payload.segment_ids), KnowledgeChunk.document_id == document_id, KnowledgeChunk.knowledge_base_id == knowledge_id).order_by(KnowledgeChunk.position)).all())
        if len(rows) != len(set(payload.segment_ids)):
            raise NotFoundError("one or more knowledge segments not found", {"segment_ids": payload.segment_ids})
        for row in rows:
            current_revision = int((row.metadata_json or {}).get("_review_revision", 1))
            expected = payload.expected_revisions.get(row.id)
            if expected is not None and expected != current_revision:
                raise ConflictError("segment revision conflict", {"segment_id": row.id, "expected_revision": expected, "actual_revision": current_revision})
        content = (payload.content or "\n\n".join(row.content for row in rows)).strip()
        if not content:
            raise AppError("merged segment content cannot be empty", code=42233, status_code=422)
        for row in rows:
            metadata = dict(row.metadata_json or {})
            history = list(metadata.get("_review_history", []))
            history.append({"operation": "merge", "at": now.isoformat(), "into": payload.segment_ids})
            metadata.update({"_review_revision": int(metadata.get("_review_revision", 1)) + 1, "_review_history": history})
            row.metadata_json = metadata
            row.enabled = False
            row.embedding_status = "pending"
            row.fts_status = "pending"
            row.embedding = None
            row.embedding_v2 = None
            row.fts_document = None
        merged = KnowledgeChunk(id=f"seg_{uuid4().hex[:20]}", knowledge_base_id=knowledge_id, document_id=document_id, parent_chunk_id=rows[0].parent_chunk_id, position=rows[0].position, chunk_type=rows[0].chunk_type, content=content, contextualized_content=content, token_count=max(1, len(content) // 4), heading_path=rows[0].heading_path or [], page_start=rows[0].page_start, page_end=rows[-1].page_end, metadata_json={"merged_segment_ids": payload.segment_ids, "_review_revision": 1}, answer=rows[0].answer, keywords_json=rows[0].keywords_json or [], enabled=True, embedding_status="pending", fts_status="pending", content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(), created_at=now, updated_at=now)
        session.add(merged)
        session.commit()
        return success(request, {"operation": "merge", "source_segment_ids": payload.segment_ids, "item": _segment_payload(merged)})


@router.post(
    "/{knowledge_id}/documents/{document_id}/chunks/review/confirm",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Confirm reviewed chunks and continue indexing",
)
async def confirm_document_chunk_review(
    knowledge_id: str,
    document_id: str,
    request: Request,
    response: Response,
    async_ingest: bool = Query(False, alias="async"),
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        run = session.scalar(
            select(KnowledgePipelineRun)
            .where(
                KnowledgePipelineRun.knowledge_base_id == knowledge_id,
                KnowledgePipelineRun.document_id == document_id,
            )
            .order_by(KnowledgePipelineRun.started_at.desc())
        )
        if async_ingest and run:
            run.status = "queued"
            run.current_stage = "embedding"
            run.progress = max(float(run.progress or 0), 65)
            run.parameters_json = {**(run.parameters_json or {}), "review_task": True}
            run.updated_at = datetime.now(UTC)
            session.commit()
    if async_ingest:
        try:
            task_id = _queue_review(knowledge_id, document_id)
        except ServiceUnavailableError:
            with _session() as session:
                failed_run = session.get(KnowledgePipelineRun, run.id) if run else None
                if failed_run:
                    failed_run.status = "failed"
                    failed_run.current_stage = "queue"
                    failed_run.error_code = "queue_unavailable"
                    failed_run.error_message = "knowledge review worker is unavailable"
                    failed_run.completed_at = datetime.now(UTC)
                    failed_run.updated_at = datetime.now(UTC)
                    session.commit()
            raise
        if run:
            with _session() as session:
                queued_run = session.get(KnowledgePipelineRun, run.id)
                if queued_run:
                    queued_run.parameters_json = {
                        **(queued_run.parameters_json or {}),
                        "task_id": task_id,
                    }
                    queued_run.updated_at = datetime.now(UTC)
                    session.commit()
        response.status_code = 202
        return success(
            request,
            {
                "document_id": document_id,
                "knowledge_base_id": knowledge_id,
                "pipeline_run_id": run.id if run else None,
                "status": "queued",
                "task_id": task_id,
            },
        )
    try:
        result = await _ingestion_pipeline().continue_after_review(
            knowledge_base_id=knowledge_id,
            document_id=document_id,
        )
    except ValueError as exc:
        raise ConflictError(str(exc), detail={"document_id": document_id}) from exc
    with _session() as session:
        document = session.get(KnowledgeDocument, document_id)
        data = result.model_dump(mode="json")
        if document:
            data["document"] = _document_payload(document)
    return success(request, data)


@router.delete(
    "/{knowledge_id}/documents/{document_id}/segments/{segment_id}",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Delete a document segment",
)
async def delete_document_segment(
    knowledge_id: str,
    document_id: str,
    segment_id: str,
    request: Request,
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        row = session.scalar(
            select(KnowledgeChunk).where(
                KnowledgeChunk.id == segment_id,
                KnowledgeChunk.document_id == document_id,
                KnowledgeChunk.knowledge_base_id == knowledge_id,
            )
        )
        if row is None:
            raise NotFoundError("knowledge segment not found", {"segment_id": segment_id})
        session.delete(row)
        session.commit()
    return success(request, {"id": segment_id, "deleted": True})


@router.get(
    "/{knowledge_id}/documents/{document_id}/segments/{segment_id}/children",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="List child chunks for a segment",
)
async def list_segment_children(
    knowledge_id: str,
    document_id: str,
    segment_id: str,
    request: Request,
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        parent = session.scalar(
            select(KnowledgeChunk).where(
                KnowledgeChunk.id == segment_id,
                KnowledgeChunk.document_id == document_id,
                KnowledgeChunk.knowledge_base_id == knowledge_id,
            )
        )
        if parent is None:
            raise NotFoundError("knowledge segment not found", {"segment_id": segment_id})
        rows = list(
            session.scalars(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.parent_chunk_id == segment_id)
                .order_by(KnowledgeChunk.position)
            ).all()
        )
    return success(request, {"items": [_segment_payload(row) for row in rows], "total": len(rows)})


@router.get(
    "/{knowledge_id}/metadata",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="List knowledge metadata fields",
)
async def list_metadata_fields(knowledge_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        rows = list(
            session.scalars(
                select(KnowledgeMetadataField)
                .where(KnowledgeMetadataField.knowledge_base_id == knowledge_id)
                .order_by(KnowledgeMetadataField.created_at)
            ).all()
        )
    return success(
        request, {"items": [_metadata_field_payload(row) for row in rows], "total": len(rows)}
    )


@router.post(
    "/{knowledge_id}/metadata",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Create a knowledge metadata field",
)
async def create_metadata_field(
    knowledge_id: str,
    payload: KnowledgeMetadataFieldCreate,
    request: Request,
):
    now = datetime.now(UTC)
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = KnowledgeMetadataField(
            id=f"meta_{uuid4().hex[:20]}",
            knowledge_base_id=knowledge_id,
            name=payload.name,
            field_type=payload.field_type,
            description=payload.description,
            built_in=payload.built_in,
            enabled=payload.enabled,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        session.refresh(row)
        return success(request, _metadata_field_payload(row))


@router.patch(
    "/{knowledge_id}/metadata/{metadata_id}",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Update a knowledge metadata field",
)
async def patch_metadata_field(
    knowledge_id: str,
    metadata_id: str,
    payload: KnowledgeMetadataFieldPatch,
    request: Request,
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = session.scalar(
            select(KnowledgeMetadataField).where(
                KnowledgeMetadataField.id == metadata_id,
                KnowledgeMetadataField.knowledge_base_id == knowledge_id,
            )
        )
        if row is None:
            raise NotFoundError("knowledge metadata field not found", {"metadata_id": metadata_id})
        values = payload.model_dump(exclude_unset=True)
        for key in ("name", "field_type", "description", "enabled"):
            if key in values:
                setattr(row, key, values[key])
        row.updated_at = datetime.now(UTC)
        session.commit()
        session.refresh(row)
        return success(request, _metadata_field_payload(row))


@router.delete(
    "/{knowledge_id}/metadata/{metadata_id}",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Delete a knowledge metadata field",
)
async def delete_metadata_field(knowledge_id: str, metadata_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = session.scalar(
            select(KnowledgeMetadataField).where(
                KnowledgeMetadataField.id == metadata_id,
                KnowledgeMetadataField.knowledge_base_id == knowledge_id,
            )
        )
        if row is None:
            raise NotFoundError("knowledge metadata field not found", {"metadata_id": metadata_id})
        session.delete(row)
        session.commit()
    return success(request, {"id": metadata_id, "deleted": True})


@router.get(
    "/{knowledge_id}/documents/{document_id}/metadata",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Get document metadata values",
)
async def get_document_metadata(knowledge_id: str, document_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        values = {}
        rows = session.execute(
            select(KnowledgeDocumentMetadata, KnowledgeMetadataField)
            .join(
                KnowledgeMetadataField,
                KnowledgeMetadataField.id == KnowledgeDocumentMetadata.field_id,
            )
            .where(
                KnowledgeDocumentMetadata.knowledge_base_id == knowledge_id,
                KnowledgeDocumentMetadata.document_id == document_id,
            )
        ).all()
        for item, field in rows:
            values[field.name] = item.value_json
    return success(request, {"document_id": document_id, "values": values})


@router.patch(
    "/{knowledge_id}/documents/{document_id}/metadata",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Update document metadata values",
)
async def patch_document_metadata(
    knowledge_id: str,
    document_id: str,
    payload: KnowledgeMetadataValuePatch,
    request: Request,
):
    now = datetime.now(UTC)
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        _require_document(session, knowledge_id, document_id)
        fields = {
            row.name: row
            for row in session.scalars(
                select(KnowledgeMetadataField).where(
                    KnowledgeMetadataField.knowledge_base_id == knowledge_id,
                    KnowledgeMetadataField.enabled.is_(True),
                )
            ).all()
        }
        for name, value in payload.values.items():
            field = fields.get(name)
            if field is None:
                raise AppError("unknown knowledge metadata field", detail={"field": name})
            item = session.scalar(
                select(KnowledgeDocumentMetadata).where(
                    KnowledgeDocumentMetadata.document_id == document_id,
                    KnowledgeDocumentMetadata.field_id == field.id,
                )
            )
            if item is None:
                item = KnowledgeDocumentMetadata(
                    id=f"docmeta_{uuid4().hex[:18]}",
                    knowledge_base_id=knowledge_id,
                    document_id=document_id,
                    field_id=field.id,
                    created_at=now,
                    updated_at=now,
                )
                session.add(item)
            item.value_json = value
            item.updated_at = now
        session.commit()
        field_by_id = {row.id: row for row in fields.values()}
        values = {
            field_by_id[item.field_id].name: item.value_json
            for item in session.scalars(
                select(KnowledgeDocumentMetadata).where(
                    KnowledgeDocumentMetadata.document_id == document_id,
                )
            ).all()
            if item.field_id in field_by_id
        }
    return success(request, {"document_id": document_id, "values": values})
