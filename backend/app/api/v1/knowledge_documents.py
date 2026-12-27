# ruff: noqa: E501, F403, F405, I001

"""Document and ingestion routes for the Knowledge domain.

The legacy knowledge router keeps the shared runtime/helpers and includes this
sub-router so the public /knowledge contract remains unchanged.
"""

from __future__ import annotations

from fastapi import APIRouter

from .knowledge import *  # noqa: F403,F401 - compatibility with shared API contracts
from .knowledge import (
    _document_payload,
    _ensure_base_access,
    _ingestion_pipeline,
    _pipeline_definition_from_base,
    _queue_client,
    _queue_prepared,
    _required_project_id,
    _require_base,
    _require_document,
    _run_payload,
    _session,
    _validate_public_url,
)

router = APIRouter()

@router.post(
    "/{knowledge_id}/documents",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Upload and ingest a knowledge document",
)
async def upload_document(
    knowledge_id: str,
    payload: KnowledgeDocumentUpload,
    request: Request,
    response: Response,
    async_ingest: bool = Query(False, alias="async"),
):
    try:
        content = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AppError("content_base64 is invalid", detail={"field": "content_base64"}) from exc
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        project_id = _required_project_id(base)
        pipeline_definition = _pipeline_definition_from_base(base)
    file_id = payload.file_id or f"file_{uuid4().hex[:16]}"
    pipeline = _ingestion_pipeline()
    queued_task_id: str | None = None
    if async_ingest:
        prepared = pipeline.prepare_ingestion(
            knowledge_base_id=knowledge_id,
            project_id=project_id,
            file_id=file_id,
            file_name=payload.file_name,
            mime_type=payload.mime_type,
            content=content,
            title=payload.title,
            review_before_index=payload.review_before_index,
            pipeline_definition=pipeline_definition,
        )
        if isinstance(prepared, IngestionResult):
            result = prepared
        else:
            queued_task_id = _queue_prepared(prepared)
            response.status_code = 202
            result = IngestionResult(
                document_id=prepared.document_id,
                knowledge_base_id=knowledge_id,
                knowledge_version_id=prepared.version_id,
                pipeline_run_id=prepared.run_id,
                status="queued",
            )
    else:
        result = await pipeline.ingest(
            knowledge_base_id=knowledge_id,
            project_id=project_id,
            file_id=file_id,
            file_name=payload.file_name,
            mime_type=payload.mime_type,
            content=content,
            title=payload.title,
            review_before_index=payload.review_before_index,
            pipeline_definition=pipeline_definition,
        )
    with _session() as session:
        document = session.get(KnowledgeDocument, result.document_id)
        data = result.model_dump(mode="json")
        if queued_task_id:
            data["task_id"] = queued_task_id
        if document:
            data["document"] = _document_payload(document)
    return success(request, data)


@router.post(
    "/{knowledge_id}/documents/url",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Fetch and ingest a public web document",
)
async def upload_url_document(
    knowledge_id: str,
    payload: KnowledgeDocumentUrlCreate,
    request: Request,
    response: Response,
    async_ingest: bool = Query(False, alias="async"),
):
    url = _validate_public_url(str(payload.url))
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        project_id = _required_project_id(base)
        pipeline_definition = _pipeline_definition_from_base(base)
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
            response = await client.get(url, headers={"User-Agent": "QCopilot-Knowledge/1.0"})
            response.raise_for_status()
            _validate_public_url(str(response.url))
            if len(response.content) > 25 * 1024 * 1024:
                raise AppError("web document exceeds the 25 MB limit", detail={"url": url})
            content = response.content
            mime_type = response.headers.get("content-type", "text/html").split(";", 1)[0]
    except httpx.HTTPError as exc:
        raise AppError("web document could not be fetched", detail={"url": url}) from exc
    parsed_url = urlparse(url)
    file_name = payload.title or Path(parsed_url.path).name or parsed_url.hostname or "web-document"
    if "." not in file_name.rsplit("/", 1)[-1]:
        file_name = f"{file_name}.html"
    pipeline = _ingestion_pipeline()
    queued_task_id: str | None = None
    file_id = f"url_{uuid4().hex[:16]}"
    if async_ingest:
        prepared = pipeline.prepare_ingestion(
            knowledge_base_id=knowledge_id,
            project_id=project_id,
            file_id=file_id,
            file_name=file_name[:512],
            mime_type=mime_type,
            content=content,
            title=payload.title or file_name,
            review_before_index=payload.review_before_index,
            pipeline_definition=pipeline_definition,
        )
        if isinstance(prepared, IngestionResult):
            result = prepared
        else:
            queued_task_id = _queue_prepared(prepared)
            response.status_code = 202
            result = IngestionResult(
                document_id=prepared.document_id,
                knowledge_base_id=knowledge_id,
                knowledge_version_id=prepared.version_id,
                pipeline_run_id=prepared.run_id,
                status="queued",
            )
    else:
        result = await pipeline.ingest(
            knowledge_base_id=knowledge_id,
            project_id=project_id,
            file_id=file_id,
            file_name=file_name[:512],
            mime_type=mime_type,
            content=content,
            title=payload.title or file_name,
            review_before_index=payload.review_before_index,
            pipeline_definition=pipeline_definition,
        )
    with _session() as session:
        document = session.get(KnowledgeDocument, result.document_id)
        if document:
            document.data_source_type = "web_page"
            document.data_source_info_json = {"url": url}
            session.commit()
        data = result.model_dump(mode="json")
        if queued_task_id:
            data["task_id"] = queued_task_id
        if document:
            data["document"] = _document_payload(document)
    return success(request, data)


@router.get(
    "/{knowledge_id}/documents",
    response_model=ApiEnvelope[KnowledgeDocumentsData],
    summary="List knowledge documents",
)
async def list_documents(
    knowledge_id: str,
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    try:
        with _session() as session:
            base = session.get(KnowledgeBase, knowledge_id)
            if base:
                _ensure_base_access(request, base)
                rows = list(
                    session.scalars(
                        select(KnowledgeDocument)
                        .where(KnowledgeDocument.knowledge_base_id == knowledge_id)
                        .order_by(KnowledgeDocument.created_at.desc())
                    ).all()
                )
                values = []
                for row in rows:
                    payload = _document_payload(row)
                    payload["chunk_count"] = int(
                        session.scalar(
                            select(func.count(KnowledgeChunk.id)).where(
                                KnowledgeChunk.document_id == row.id,
                                KnowledgeChunk.enabled.is_(True),
                            )
                        )
                        or 0
                    )
                    values.append(KnowledgeDocumentRead.model_validate(payload))
                start = (page - 1) * page_size
                return success(
                    request,
                    KnowledgeDocumentsData(
                        items=values[start : start + page_size],
                        total=len(values),
                        page=page,
                        page_size=page_size,
                    ),
                )
    except SQLAlchemyError:
        pass
    if knowledge_runtime.settings.repository != "memory":
        raise NotFoundError("knowledge base not found", {"knowledge_id": knowledge_id})
    if not mock_repository.get_knowledge(knowledge_id):
        raise NotFoundError("knowledge base not found", {"knowledge_id": knowledge_id})
    items = [
        KnowledgeDocumentRead.model_validate(item)
        for item in mock_repository.list_documents(knowledge_id)
    ]
    start = (page - 1) * page_size
    return success(
        request,
        KnowledgeDocumentsData(
            items=items[start : start + page_size], total=len(items), page=page, page_size=page_size
        ),
    )


@router.get(
    "/{knowledge_id}/documents/{document_id}",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Get knowledge document detail",
)
async def get_document(knowledge_id: str, document_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = session.scalar(
            select(KnowledgeDocument).where(
                KnowledgeDocument.id == document_id,
                KnowledgeDocument.knowledge_base_id == knowledge_id,
            )
        )
        if row is None:
            raise NotFoundError("knowledge document not found", {"document_id": document_id})
        chunk_count = session.scalar(
            select(func.count(KnowledgeChunk.id)).where(KnowledgeChunk.document_id == document_id)
        )
        return success(
            request,
            {
                **_document_payload(row),
                "parser": row.parser_type,
                "parser_version": row.parser_version,
                "pipeline_version": row.pipeline_version,
                "chunk_count": int(chunk_count or 0),
                "metadata": row.metadata_json or {},
                "error": row.error_message,
            },
        )


@router.patch(
    "/{knowledge_id}/documents/{document_id}",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Update knowledge document state",
)
async def patch_document(
    knowledge_id: str,
    document_id: str,
    payload: KnowledgeDocumentPatch,
    request: Request,
):
    values = payload.model_dump(exclude_unset=True)
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = _require_document(session, knowledge_id, document_id)
        if "name" in values:
            row.file_name = values["name"]
        if "title" in values:
            row.title = values["title"] or row.file_name
        if "enabled" in values:
            row.enabled = bool(values["enabled"])
            if not row.enabled:
                row.display_status = "disabled"
            elif row.status == "disabled":
                row.status = "ready"
                row.display_status = "ready"
        if "archived" in values:
            row.archived = bool(values["archived"])
        if "is_paused" in values:
            row.is_paused = bool(values["is_paused"])
        row.updated_at = datetime.now(UTC)
        session.commit()
        session.refresh(row)
        return success(request, _document_payload(row))


@router.delete(
    "/{knowledge_id}/documents/{document_id}",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Disable a knowledge document",
)
async def delete_document(knowledge_id: str, document_id: str, request: Request):
    now = datetime.now(UTC)
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = _require_document(session, knowledge_id, document_id)
        row.status = "disabled"
        row.display_status = "disabled"
        row.enabled = False
        row.archived = True
        row.updated_at = now
        session.query(KnowledgeChunk).filter(
            KnowledgeChunk.document_id == document_id
        ).update({"enabled": False, "updated_at": now}, synchronize_session=False)
        session.commit()
    return success(request, {"id": document_id, "deleted": True})


@router.get(
    "/{knowledge_id}/documents/{document_id}/indexing-status",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Get document indexing status",
)
async def get_document_indexing_status(knowledge_id: str, document_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = _require_document(session, knowledge_id, document_id)
        run = session.scalar(
            select(KnowledgePipelineRun)
            .where(KnowledgePipelineRun.document_id == document_id)
            .order_by(KnowledgePipelineRun.started_at.desc())
        )
        return success(
            request,
            {
                "document_id": document_id,
                "status": row.status,
                "display_status": _document_payload(row)["display_status"],
                "paused": row.is_paused,
                "enabled": row.enabled,
                "progress": run.progress if run else (100 if row.status == "ready" else 0),
                "stage": (
                    run.current_stage if run else ("publish" if row.status == "ready" else "source")
                ),
                "error": row.error_message,
                "pipeline_run": _run_payload(run) if run else None,
            },
        )


@router.post(
    "/{knowledge_id}/documents/{document_id}/pause",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Pause document processing",
)
async def pause_document(knowledge_id: str, document_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = _require_document(session, knowledge_id, document_id)
        row.is_paused = True
        row.display_status = "paused"
        row.updated_at = datetime.now(UTC)
        session.commit()
        session.refresh(row)
        return success(request, _document_payload(row))


@router.post(
    "/{knowledge_id}/documents/{document_id}/resume",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Resume document processing",
)
async def resume_document(knowledge_id: str, document_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = _require_document(session, knowledge_id, document_id)
        row.is_paused = False
        row.display_status = row.status
        row.updated_at = datetime.now(UTC)
        session.commit()
        session.refresh(row)
        return success(request, _document_payload(row))


@router.post(
    "/{knowledge_id}/documents/{document_id}/reindex",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Reindex a knowledge document",
)
async def reindex_document(
    knowledge_id: str,
    document_id: str,
    request: Request,
    response: Response,
    async_ingest: bool = Query(False, alias="async"),
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        row = _require_document(session, knowledge_id, document_id)
        project_id = _required_project_id(base)
        try:
            content = _ingestion_pipeline().storage.get(row.file_id)
        except FileNotFoundError as exc:
            raise AppError(
                "document source file is unavailable", detail={"document_id": document_id}
            ) from exc
        file_name = row.file_name
        mime_type = row.mime_type
        title = row.title
        pipeline_definition = _pipeline_definition_from_base(base)
    pipeline = _ingestion_pipeline()
    queued_task_id: str | None = None
    if async_ingest:
        prepared = pipeline.prepare_ingestion(
            knowledge_base_id=knowledge_id,
            project_id=project_id,
            file_id=f"file_{uuid4().hex[:16]}",
            file_name=file_name,
            mime_type=mime_type,
            content=content,
            title=title,
            duplicate_policy="replace",
            review_before_index=True,
            pipeline_definition=pipeline_definition,
        )
        if isinstance(prepared, IngestionResult):
            result = prepared
        else:
            queued_task_id = _queue_prepared(prepared)
            response.status_code = 202
            result = IngestionResult(
                document_id=prepared.document_id,
                knowledge_base_id=knowledge_id,
                knowledge_version_id=prepared.version_id,
                pipeline_run_id=prepared.run_id,
                status="queued",
            )
    else:
        result = await pipeline.ingest(
            knowledge_base_id=knowledge_id,
            project_id=project_id,
            file_id=f"file_{uuid4().hex[:16]}",
            file_name=file_name,
            mime_type=mime_type,
            content=content,
            title=title,
            duplicate_policy="replace",
            review_before_index=True,
            pipeline_definition=pipeline_definition,
        )
    with _session() as session:
        document = session.get(KnowledgeDocument, result.document_id)
        data = result.model_dump(mode="json")
        if queued_task_id:
            data["task_id"] = queued_task_id
        if document:
            data["document"] = _document_payload(document)
    return success(request, data)


@router.post(
    "/{knowledge_id}/build",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Build knowledge base",
)
async def build_knowledge(
    knowledge_id: str,
    payload: KnowledgeBuildRequest,
    request: Request,
    response: Response,
    async_ingest: bool = Query(False, alias="async"),
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        statement = select(KnowledgeDocument).where(
            KnowledgeDocument.knowledge_base_id == knowledge_id
        )
        if payload.document_ids:
            statement = statement.where(KnowledgeDocument.id.in_(payload.document_ids))
        documents = list(session.scalars(statement).all())
        project_id = _required_project_id(base)
        pipeline_definition = _pipeline_definition_from_base(base)
    results = []
    queued_task_ids: list[str] = []
    storage = _ingestion_pipeline().storage
    pipeline = _ingestion_pipeline()
    for document in documents:
        try:
            content = storage.get(document.file_id)
        except FileNotFoundError:
            continue
        if async_ingest:
            prepared = pipeline.prepare_ingestion(
                knowledge_base_id=knowledge_id,
                project_id=project_id,
                file_id=document.file_id,
                file_name=document.file_name,
                mime_type=document.mime_type,
                content=content,
                title=document.title,
                duplicate_policy=payload.duplicate_policy,
                review_before_index=payload.review_before_index,
                pipeline_definition=pipeline_definition,
            )
            if isinstance(prepared, IngestionResult):
                results.append(prepared)
            else:
                task_id = _queue_prepared(prepared)
                queued_task_ids.append(task_id)
                results.append(
                    IngestionResult(
                        document_id=prepared.document_id,
                        knowledge_base_id=knowledge_id,
                        knowledge_version_id=prepared.version_id,
                        pipeline_run_id=prepared.run_id,
                        status="queued",
                    )
                )
        else:
            results.append(
                await pipeline.ingest(
                    knowledge_base_id=knowledge_id,
                    project_id=project_id,
                    file_id=document.file_id,
                    file_name=document.file_name,
                    mime_type=document.mime_type,
                    content=content,
                    title=document.title,
                    duplicate_policy=payload.duplicate_policy,
                    review_before_index=payload.review_before_index,
                    pipeline_definition=pipeline_definition,
                )
            )
    with _session() as session:
        runs = list(
            session.scalars(
                select(KnowledgePipelineRun)
                .where(KnowledgePipelineRun.knowledge_base_id == knowledge_id)
                .order_by(KnowledgePipelineRun.started_at.desc())
                .limit(20)
            ).all()
        )
    overall_status = (
        "queued"
        if queued_task_ids
        else
        "waiting_review"
        if any(item.status == "waiting_review" for item in results)
        else "completed"
    )
    if queued_task_ids:
        response.status_code = 202
    return success(
        request,
        {
            "knowledge_base_id": knowledge_id,
            "status": overall_status,
            "results": [item.model_dump(mode="json") for item in results],
            "task_ids": queued_task_ids,
            "pipeline_runs": [_run_payload(item) for item in runs],
        },
    )


@router.get(
    "/{knowledge_id}/pipeline-runs",
    response_model=ApiEnvelope[PageData[KnowledgePipelineRunRead]],
    summary="List knowledge pipeline runs",
)
async def list_pipeline_runs(
    knowledge_id: str,
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        rows = list(
            session.scalars(
                select(KnowledgePipelineRun)
                .where(KnowledgePipelineRun.knowledge_base_id == knowledge_id)
                .order_by(KnowledgePipelineRun.started_at.desc())
            ).all()
        )
    start = (page - 1) * page_size
    values = [KnowledgePipelineRunRead.model_validate(_run_payload(row)) for row in rows]
    return success(
        request,
        PageData(
            items=values[start : start + page_size],
            total=len(values),
            page=page,
            page_size=page_size,
        ),
    )


@router.post(
    "/{knowledge_id}/pipeline-runs/{run_id}/cancel",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Cancel a queued knowledge pipeline run",
)
async def cancel_pipeline_run(knowledge_id: str, run_id: str, request: Request):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        run = session.scalar(
            select(KnowledgePipelineRun).where(
                KnowledgePipelineRun.id == run_id,
                KnowledgePipelineRun.knowledge_base_id == knowledge_id,
            )
        )
        if run is None:
            raise NotFoundError("knowledge pipeline run not found", {"run_id": run_id})
        if run.status in {"completed", "failed", "cancelled"}:
            raise ConflictError(
                "pipeline run is already terminal",
                {"run_id": run_id, "status": run.status},
            )
        if run.status != "queued":
            raise ConflictError(
                "only queued pipeline runs can be cancelled safely",
                {"run_id": run_id, "status": run.status},
            )
        task_id = (run.parameters_json or {}).get("task_id")
        run.status = "cancelled"
        run.current_stage = "queue"
        run.error_code = "cancelled_by_user"
        run.error_message = "cancelled by user before worker execution"
        run.completed_at = datetime.now(UTC)
        run.updated_at = datetime.now(UTC)
        document = session.get(KnowledgeDocument, run.document_id) if run.document_id else None
        if document:
            document.status = "cancelled"
            document.display_status = "cancelled"
            document.updated_at = datetime.now(UTC)
        version = session.get(KnowledgeVersion, run.knowledge_version_id)
        if version:
            version.status = "cancelled"
        session.commit()
    if task_id:
        try:
            _queue_client().revoke_pending(str(task_id))
        except Exception:
            # The durable cancellation is authoritative; a worker that already
            # acknowledged the message will see the terminal run and return.
            pass
    return success(request, {"run_id": run_id, "status": "cancelled"}, "pipeline run cancelled")


@router.post(
    "/{knowledge_id}/pipeline-runs/{run_id}/retry",
    response_model=ApiEnvelope[dict[str, Any]],
    summary="Retry a failed or cancelled knowledge pipeline run",
)
async def retry_pipeline_run(
    knowledge_id: str,
    run_id: str,
    request: Request,
    response: Response,
):
    with _session() as session:
        base = _require_base(session, knowledge_id)
        _ensure_base_access(request, base)
        run = session.scalar(
            select(KnowledgePipelineRun).where(
                KnowledgePipelineRun.id == run_id,
                KnowledgePipelineRun.knowledge_base_id == knowledge_id,
            )
        )
        if run is None:
            raise NotFoundError("knowledge pipeline run not found", {"run_id": run_id})
        if run.status not in {"failed", "cancelled"}:
            raise ConflictError(
                "only failed or cancelled pipeline runs can be retried",
                {"run_id": run_id, "status": run.status},
            )
        document = _require_document(session, knowledge_id, run.document_id or "")
        project_id = _required_project_id(base)
        definition = (run.parameters_json or {}).get("pipeline_definition") or _pipeline_definition_from_base(base)
        review_before_index = bool((run.parameters_json or {}).get("review_before_index", False))
        try:
            content = _ingestion_pipeline().storage.get(document.file_id)
        except FileNotFoundError as exc:
            raise AppError(
                "document source file is unavailable",
                detail={"document_id": document.id},
            ) from exc
    pipeline = _ingestion_pipeline()
    prepared = pipeline.prepare_ingestion(
        knowledge_base_id=knowledge_id,
        project_id=project_id,
        file_id=f"retry_{uuid4().hex[:16]}",
        file_name=document.file_name,
        mime_type=document.mime_type,
        content=content,
        title=document.title,
        duplicate_policy="new_version",
        review_before_index=review_before_index,
        pipeline_definition=definition,
    )
    if isinstance(prepared, IngestionResult):
        raise ConflictError("retry unexpectedly matched an existing document")
    task_id = _queue_prepared(prepared)
    response.status_code = 202
    return success(
        request,
        {
            "run_id": prepared.run_id,
            "pipeline_run_id": prepared.run_id,
            "document_id": prepared.document_id,
            "knowledge_version_id": prepared.version_id,
            "status": "queued",
            "task_id": task_id,
        },
        "pipeline retry queued",
    )
