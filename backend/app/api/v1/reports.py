from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, StreamingResponse

from app.core.config import get_settings
from app.core.exceptions import AppError, NotFoundError, PermissionDeniedError
from app.core.response import ApiEnvelope, success
from app.core.security import get_current_user, has_project_access, has_project_read_access
from app.platform.runs import resolve_event_cursor
from app.reporting.api_service import ReportAgentError, ReportAgentService
from app.reporting.events import PostgresReportEventRepository, stream_report_events
from app.reporting.runtime import PostgresReportRuntimeRepository
from app.schemas.models import ReportListData, ReportRead, ReportTemplatesData
from app.schemas.reporting import (
    ReportExportRequest,
    ReportGenerateRequest,
    ReportPlanRequest,
    ReportSectionOverrideRequest,
    ReportTemplateCreateRequest,
    ReportTemplateSearchRequest,
    ReportTemplateUpdateRequest,
)

router = APIRouter()
REPORT_USER_DEPENDENCY = Depends(get_current_user)


def _report_database_url() -> str:
    settings = get_settings()
    return settings.report_database_url or settings.stage4_database_url


def _report_permissions(user: dict[str, str]) -> tuple[str, ...]:
    permissions = set(user.get("permissions", []))
    if "*" in permissions or user.get("role") in {"admin", "系统管理员", "role_admin"}:
        return ("admin",)
    return tuple(sorted(permissions))


def _project_visible(user: dict[str, str], project_id: str | None) -> bool:
    return bool(project_id and has_project_read_access(user, project_id))


def _project_writable(user: dict[str, str], project_id: str | None) -> bool:
    return bool(project_id and has_project_access(user, project_id))


def _template_visible(user: dict[str, str], project_id: str | None) -> bool:
    return project_id is None or _project_visible(user, project_id)


def _ensure_request_project(request: Request, project_id: str) -> None:
    header_project_id = request.headers.get("X-Project-Id")
    if not header_project_id:
        raise AppError(
            "project context is required",
            code=40001,
            detail={"code": "missing_project_context", "project_id": project_id},
            status_code=400,
        )
    if header_project_id != project_id:
        raise PermissionDeniedError(
            "project context does not match the requested resource",
            detail={"code": "project_context_mismatch", "project_id": project_id},
        )


def _ensure_template_access(service: ReportAgentService, template_id: str, user: dict[str, str]):
    data = service.get_template(template_id)
    project_id = data.get("template", {}).get("projectId")
    if not _template_visible(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    return data


def _authorize_report_run(
    user: dict[str, str], run_id: str, request: Request, *, writable: bool = False
):
    run = PostgresReportRuntimeRepository(_report_database_url()).get_run(run_id)
    if run is None:
        raise NotFoundError("report run not found", {"run_id": run_id})
    allowed = (
        _project_writable(user, run.project_id)
        if writable
        else _project_visible(user, run.project_id)
    )
    if not allowed:
        raise PermissionDeniedError(detail={"project_id": run.project_id})
    _ensure_request_project(request, run.project_id)
    return run


def _report_error(error: ReportAgentError) -> None:
    status_code = (
        503
        if error.code == "queue_unavailable"
        else 403
        if error.code == "project_forbidden"
        else 409
    )
    raise AppError(
        error.message,
        code=50300 if status_code == 503 else 40900,
        detail={"status": error.status, "error_code": error.code},
        status_code=status_code,
    )


@router.get("", response_model=ApiEnvelope[ReportListData], summary="List reports")
async def list_reports(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    project_id: str | None = Query(default=None),
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    header_project_id = request.headers.get("X-Project-Id")
    if header_project_id and project_id and header_project_id != project_id:
        raise PermissionDeniedError(detail={"code": "project_context_mismatch"})
    project_id = project_id or header_project_id
    if not project_id:
        raise AppError(
            "project context is required",
            code=40001,
            detail={"code": "missing_project_context"},
            status_code=400,
        )
    if not _project_visible(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    try:
        data = ReportAgentService().list_reports(page, page_size, project_id)
    except ReportAgentError as exc:
        _report_error(exc)
    if "*" not in set(user.get("permissions", [])):
        data["items"] = [
            item for item in data["items"] if _project_visible(user, item.get("project"))
        ]
        data["total"] = len(data["items"])
    return success(request, data)


@router.get("/exports", summary="List persisted report export artifacts")
async def list_report_exports(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    project_id: str | None = Query(default=None),
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    header_project_id = request.headers.get("X-Project-Id")
    if header_project_id and project_id and header_project_id != project_id:
        raise PermissionDeniedError(detail={"code": "project_context_mismatch"})
    project_id = project_id or header_project_id
    if not project_id:
        raise AppError(
            "project context is required",
            code=40001,
            detail={"code": "missing_project_context"},
            status_code=400,
        )
    if not _project_visible(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    try:
        data = ReportAgentService().list_exports(page, page_size, project_id)
    except ReportAgentError as exc:
        _report_error(exc)
    if "*" not in set(user.get("permissions", [])):
        data["items"] = [
            item for item in data["items"] if _project_visible(user, item.get("project_id"))
        ]
        data["total"] = len(data["items"])
    return success(request, data)


@router.get(
    "/templates", response_model=ApiEnvelope[ReportTemplatesData], summary="List report templates"
)
async def list_report_templates(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    project_id: str | None = Query(default=None),
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    header_project_id = request.headers.get("X-Project-Id")
    if header_project_id and project_id and header_project_id != project_id:
        raise PermissionDeniedError(detail={"code": "project_context_mismatch"})
    project_id = project_id or header_project_id
    if not project_id:
        raise AppError(
            "project context is required",
            code=40001,
            detail={"code": "missing_project_context"},
            status_code=400,
        )
    if not _project_visible(user, project_id):
        raise PermissionDeniedError(detail={"project_id": project_id})
    try:
        data = ReportAgentService().list_templates(page, page_size, project_id)
    except ReportAgentError as exc:
        _report_error(exc)
    if "*" not in set(user.get("permissions", [])):
        data["items"] = [
            item for item in data["items"] if _template_visible(user, item.get("project_id"))
        ]
        data["total"] = len(data["items"])
    return success(request, data)


@router.get("/templates/{template_id}", summary="Get a persisted report template version")
async def get_report_template(
    template_id: str,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    try:
        data = _ensure_template_access(ReportAgentService(), template_id, user)
    except ReportAgentError as exc:
        if exc.code == "template_not_found":
            raise NotFoundError(exc.message, {"template_id": template_id}) from exc
        _report_error(exc)
    template_project_id = data.get("template", {}).get("projectId")
    if template_project_id:
        _ensure_request_project(request, template_project_id)
    return success(request, data)


@router.post("/templates", summary="Create a persisted report template")
async def create_report_template(
    payload: ReportTemplateCreateRequest,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    if payload.project_id:
        _ensure_request_project(request, payload.project_id)
    if payload.project_id and not _project_writable(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    try:
        data = ReportAgentService().create_template(payload, user_id=user["id"])
    except ReportAgentError as exc:
        _report_error(exc)
    return success(request, data, "report template created")


@router.patch("/templates/{template_id}", summary="Create a new persisted report template version")
async def update_report_template(
    template_id: str,
    payload: ReportTemplateUpdateRequest,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    try:
        service = ReportAgentService()
        source = _ensure_template_access(service, template_id, user)
        source_project_id = source.get("template", {}).get("projectId")
        if source_project_id:
            _ensure_request_project(request, source_project_id)
        if payload.project_id:
            _ensure_request_project(request, payload.project_id)
        if payload.project_id and not _project_writable(user, payload.project_id):
            raise PermissionDeniedError(detail={"project_id": payload.project_id})
        data = service.update_template(template_id, payload, user_id=user["id"])
    except ReportAgentError as exc:
        if exc.code == "template_not_found":
            raise NotFoundError(exc.message, {"template_id": template_id}) from exc
        _report_error(exc)
    return success(request, data, "report template version saved")


@router.post("/templates/{template_id}/copy", summary="Copy a report template")
async def copy_report_template(
    template_id: str,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    try:
        service = ReportAgentService()
        source = _ensure_template_access(service, template_id, user)
        source_project_id = source.get("template", {}).get("projectId")
        if source_project_id:
            _ensure_request_project(request, source_project_id)
            if not _project_writable(user, source_project_id):
                raise PermissionDeniedError(detail={"project_id": source_project_id})
        data = service.copy_template(template_id, user_id=user["id"])
    except ReportAgentError as exc:
        if exc.code == "template_not_found":
            raise NotFoundError(exc.message, {"template_id": template_id}) from exc
        _report_error(exc)
    return success(request, data, "report template copied")


@router.delete("/templates/{template_id}", summary="Archive a report template")
async def archive_report_template(
    template_id: str,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    try:
        service = ReportAgentService()
        source = _ensure_template_access(service, template_id, user)
        source_project_id = source.get("template", {}).get("projectId")
        if source_project_id:
            _ensure_request_project(request, source_project_id)
            if not _project_writable(user, source_project_id):
                raise PermissionDeniedError(detail={"project_id": source_project_id})
        data = service.archive_template(template_id, user_id=user["id"])
    except ReportAgentError as exc:
        if exc.code == "template_not_found":
            raise NotFoundError(exc.message, {"template_id": template_id}) from exc
        _report_error(exc)
    return success(request, data, "report template archived")


@router.post(
    "/search-template",
    summary="Resolve a controlled report template",
)
@router.post("/search_template", include_in_schema=False)
async def search_report_template(
    payload: ReportTemplateSearchRequest,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    project_id = payload.project_id or request.headers.get("X-Project-Id")
    if not project_id:
        raise AppError(
            "project context is required",
            code=40001,
            detail={"code": "missing_project_context"},
            status_code=400,
        )
    _ensure_request_project(request, project_id)
    if not _project_visible(user, project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    payload = payload.model_copy(update={"project_id": project_id})
    try:
        data = ReportAgentService().search_templates(payload)
    except ReportAgentError as exc:
        _report_error(exc)
    return success(request, data)


@router.post("/plan", summary="Create a persisted report plan")
async def plan_report(
    payload: ReportPlanRequest,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    _ensure_request_project(request, payload.project_id)
    if not _project_writable(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    try:
        data = ReportAgentService().plan(
            payload,
            user_id=user["id"],
            permissions=_report_permissions(user),
        )
    except ReportAgentError as exc:
        _report_error(exc)
    return success(request, data)


@router.post("/generate", summary="Enqueue a persisted report run")
async def generate_report(
    payload: ReportGenerateRequest,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    _ensure_request_project(request, payload.project_id)
    if not _project_writable(user, payload.project_id):
        raise PermissionDeniedError(detail={"project_id": payload.project_id})
    try:
        data = ReportAgentService().generate(
            payload,
            user_id=user["id"],
            permissions=_report_permissions(user),
        )
    except ReportAgentError as exc:
        _report_error(exc)
    return success(request, data)


@router.get("/runs/{run_id}", summary="Get a persisted report run")
async def get_report_run(
    run_id: str,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    try:
        data = ReportAgentService().get_run_detail(run_id)
    except ReportAgentError as exc:
        if exc.code == "run_not_found":
            raise NotFoundError(exc.message, {"run_id": run_id}) from exc
        _report_error(exc)
    if not _project_visible(user, data.get("project")):
        raise PermissionDeniedError(detail={"project_id": data.get("project")})
    _ensure_request_project(request, str(data.get("project") or ""))
    return success(request, data)


@router.post("/runs/{run_id}/resume", summary="Resume a report run")
async def resume_report_run(
    run_id: str,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    _authorize_report_run(user, run_id, request, writable=True)
    try:
        data = ReportAgentService().resume(run_id)
    except ReportAgentError as exc:
        _report_error(exc)
    return success(request, data)


@router.post("/runs/{run_id}/pause", summary="Pause a report run")
async def pause_report_run(
    run_id: str,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    _authorize_report_run(user, run_id, request, writable=True)
    try:
        data = ReportAgentService().pause(run_id)
    except ReportAgentError as exc:
        _report_error(exc)
    return success(request, data)


@router.post("/runs/{run_id}/cancel", summary="Cancel a report run")
async def cancel_report_run(
    run_id: str,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    _authorize_report_run(user, run_id, request, writable=True)
    try:
        data = ReportAgentService().cancel(run_id)
    except ReportAgentError as exc:
        _report_error(exc)
    return success(request, data)


@router.post(
    "/runs/{run_id}/sections/{section_key}/regenerate",
    summary="Regenerate a report section",
)
async def regenerate_report_section(
    run_id: str,
    section_key: str,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    _authorize_report_run(user, run_id, request, writable=True)
    try:
        data = ReportAgentService().regenerate_section(
            run_id,
            section_key,
            user_id=user["id"],
            permissions=_report_permissions(user),
        )
    except ReportAgentError as exc:
        _report_error(exc)
    return success(request, data)


@router.post(
    "/runs/{run_id}/sections/{section_key}/override",
    summary="Save a manual section override",
)
async def override_report_section(
    run_id: str,
    section_key: str,
    payload: ReportSectionOverrideRequest,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    _authorize_report_run(user, run_id, request, writable=True)
    try:
        data = ReportAgentService().override_section(
            run_id,
            section_key,
            payload.content,
            user_id=user["id"],
            permissions=_report_permissions(user),
        )
    except ReportAgentError as exc:
        _report_error(exc)
    return success(request, data)


@router.post("/runs/{run_id}/export", summary="Export an independent DOCX or PDF")
async def export_report_run(
    run_id: str,
    payload: ReportExportRequest,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    _authorize_report_run(user, run_id, request, writable=True)
    try:
        data = ReportAgentService().export(
            run_id,
            payload.format,
            user_id=user["id"],
            permissions=_report_permissions(user),
        )
    except ReportAgentError as exc:
        _report_error(exc)
    return success(request, data)


@router.get(
    "/runs/{run_id}/artifacts/{artifact_id}/download",
    summary="Download a healthy report Artifact",
)
async def download_report_artifact(
    run_id: str,
    artifact_id: str,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    _authorize_report_run(user, run_id, request)
    try:
        data = ReportAgentService().download_artifact(
            run_id,
            artifact_id,
            user_id=user["id"],
            permissions=_report_permissions(user),
        )
    except ReportAgentError as exc:
        if exc.code == "run_not_found" or exc.code == "artifact_not_found":
            raise NotFoundError(
                exc.message, {"run_id": run_id, "artifact_id": artifact_id}
            ) from exc
        _report_error(exc)
    return FileResponse(
        data["path"],
        media_type=data["media_type"],
        filename=data["filename"],
        headers={"X-QCopilot-Artifact-Id": data["artifact_id"]},
    )


@router.get("/runs/{run_id}/events", summary="List persisted report events")
async def list_report_run_events(
    run_id: str,
    request: Request,
    after_sequence: int = Query(0, ge=0),
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    runtime_repository = PostgresReportRuntimeRepository(_report_database_url())
    run = runtime_repository.get_run(run_id)
    if run is None:
        raise NotFoundError("report run not found", {"run_id": run_id})
    if not _project_visible(user, run.project_id):
        raise PermissionDeniedError(detail={"project_id": run.project_id})
    _ensure_request_project(request, run.project_id)
    event_repository = PostgresReportEventRepository(_report_database_url())
    cursor = resolve_event_cursor(request, after_sequence)
    return success(
        request,
        {"run_id": run_id, "items": event_repository.list_events(run_id, cursor)},
    )


@router.get("/runs/{run_id}/events/stream", summary="Stream report events")
async def stream_report_run_events(
    run_id: str,
    request: Request,
    after_sequence: int = Query(0, ge=0),
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    runtime_repository = PostgresReportRuntimeRepository(_report_database_url())
    run = runtime_repository.get_run(run_id)
    if run is None:
        raise NotFoundError("report run not found", {"run_id": run_id})
    if not _project_visible(user, run.project_id):
        raise PermissionDeniedError(detail={"project_id": run.project_id})
    _ensure_request_project(request, run.project_id)
    event_repository = PostgresReportEventRepository(_report_database_url())
    cursor = resolve_event_cursor(request, after_sequence)

    def terminal() -> bool:
        run = runtime_repository.get_run(run_id)
        return bool(run and run.status in {"completed", "failed", "cancelled"})

    return StreamingResponse(
        stream_report_events(
            event_repository,
            run_id,
            after_sequence=cursor,
            terminal=terminal,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{report_id}", response_model=ApiEnvelope[ReportRead], summary="Get report detail")
async def get_report(
    report_id: str,
    request: Request,
    user: dict[str, str] = REPORT_USER_DEPENDENCY,
):
    try:
        item = ReportAgentService().get_report(report_id)
    except ReportAgentError as exc:
        if exc.code == "report_not_found":
            raise NotFoundError(exc.message, {"report_id": report_id}) from exc
        _report_error(exc)
    if not _project_visible(user, item.get("project")):
        raise PermissionDeniedError(detail={"project_id": item.get("project")})
    _ensure_request_project(request, str(item.get("project") or ""))
    return success(request, item)
