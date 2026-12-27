import asyncio
import logging
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.orchestrator import copilot_orchestrator
from app.api.router import api_router
from app.bootstrap.container import build_container
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.logging import configure_logging
from app.core.metrics import metrics_registry
from app.core.rate_limit import RateLimiterUnavailable, build_rate_limiter
from app.core.request_limits import RequestBodyLimitMiddleware
from app.core.response import error_payload, success
from app.platform.runs import RunReconciler
from app.workflow.service import workflow_service

configure_logging()
logger = logging.getLogger(__name__)
app_settings = get_settings()
rate_limiter = build_rate_limiter(
    app_settings.redis_url, production=app_settings.is_production_runtime
)
container = build_container(
    settings=app_settings,
    copilot_orchestrator=copilot_orchestrator,
    workflow_service=workflow_service,
    rate_limiter=rate_limiter,
)
platform_readiness = container.platform_readiness


def _record_http_response(method: str, path: str, status_code: int) -> None:
    metrics_registry.inc(
        "qcopilot_http_responses_total",
        labels={
            "method": method,
            "path": path,
            "status_class": f"{status_code // 100}xx",
        },
    )


@asynccontextmanager
async def lifespan(application: FastAPI):
    active_container = getattr(application.state, "container", container)
    try:
        await active_container.copilot_orchestrator.startup()
    except Exception:
        # Keep liveness and readiness endpoints available during a real
        # dependency outage; readiness remains fail-closed and reports 503.
        logger.exception("copilot runtime startup dependency unavailable")
    try:
        active_container.workflow_service.startup()
    except Exception:
        logger.exception("workflow runtime startup dependency unavailable")
    reconcile_task = None
    if active_container.settings.workflow_persistence.lower() == "postgres":
        try:
            RunReconciler(active_container.settings.database_url).reconcile(dry_run=False)
            reconcile_task = asyncio.create_task(
                _run_reconcile_loop(active_container.settings), name="run-reconciler"
            )
        except Exception:
            logger.exception("run reconciler startup failed")
    try:
        yield
    finally:
        if reconcile_task is not None:
            reconcile_task.cancel()
        try:
            await active_container.copilot_orchestrator.shutdown()
        except Exception:
            logger.exception("copilot runtime shutdown failed")


async def _run_reconcile_loop(runtime_settings) -> None:
    while True:
        await asyncio.sleep(max(15, runtime_settings.run_reconcile_interval_seconds))
        try:
            await asyncio.to_thread(
                RunReconciler(runtime_settings.database_url).reconcile, dry_run=False
            )
        except Exception:
            logger.exception("periodic run reconciliation failed")


async def request_id_middleware(request: Request, call_next):
    active_container = getattr(request.app.state, "container", container)
    runtime_settings = active_container.settings
    started_at = perf_counter()
    request.state.request_id = request.headers.get("X-Request-ID") or f"req_{uuid4().hex[:12]}"
    request.state.trace_id = request.headers.get("X-Trace-ID") or f"trace_{uuid4().hex[:12]}"
    metric_path = "/".join(request.url.path.split("/")[:4]) or "/"
    metrics_registry.inc(
        "qcopilot_requests_total",
        labels={"method": request.method, "path": metric_path},
    )
    if request.method != "OPTIONS":
        content_length = request.headers.get("content-length")
        if (
            content_length
            and content_length.isdigit()
            and int(content_length) > runtime_settings.request_max_body_size_bytes
        ):
            metrics_registry.inc(
                "qcopilot_http_rejections_total",
                labels={"reason": "body_too_large", "path": metric_path},
            )
            _record_http_response(request.method, metric_path, 413)
            response = JSONResponse(
                status_code=413,
                content=error_payload(
                    request,
                    41301,
                    "request body exceeds the configured size limit",
                    {"max_bytes": runtime_settings.request_max_body_size_bytes},
                ),
            )
            response.headers["X-Request-ID"] = request.state.request_id
            response.headers["X-Trace-ID"] = request.state.trace_id
            return response

        policy = _rate_limit_policy(request.url.path, runtime_settings)
        if runtime_settings.rate_limit_enabled and policy:
            if runtime_settings.is_production_runtime and not getattr(
                active_container.rate_limiter, "is_shared", False
            ):
                metrics_registry.inc(
                    "qcopilot_http_rejections_total",
                    labels={"reason": "rate_limiter_unavailable", "path": metric_path},
                )
                _record_http_response(request.method, metric_path, 503)
                response = JSONResponse(
                    status_code=503,
                    content=error_payload(
                        request,
                        50311,
                        "shared rate limiter is unavailable",
                    ),
                    headers={"Retry-After": "5"},
                )
                response.headers["X-Request-ID"] = request.state.request_id
                response.headers["X-Trace-ID"] = request.state.trace_id
                return response
            limit = policy[1]
            try:
                allowed, retry_after = active_container.rate_limiter.allow(
                    f"{request.client.host if request.client else 'unknown'}:{policy[0]}",
                    limit=limit,
                    window_seconds=runtime_settings.rate_limit_window_seconds,
                )
            except RateLimiterUnavailable:
                metrics_registry.inc(
                    "qcopilot_http_rejections_total",
                    labels={"reason": "rate_limiter_unavailable", "path": metric_path},
                )
                _record_http_response(request.method, metric_path, 503)
                response = JSONResponse(
                    status_code=503,
                    content=error_payload(
                        request,
                        50311,
                        "shared rate limiter is unavailable",
                    ),
                    headers={"Retry-After": "5"},
                )
                response.headers["X-Request-ID"] = request.state.request_id
                response.headers["X-Trace-ID"] = request.state.trace_id
                return response
            if not allowed:
                metrics_registry.inc(
                    "qcopilot_http_rejections_total",
                    labels={"reason": "rate_limit_exceeded", "path": metric_path},
                )
                _record_http_response(request.method, metric_path, 429)
                response = JSONResponse(
                    status_code=429,
                    content=error_payload(
                        request,
                        42900,
                        "request rate limit exceeded",
                        {"scope": policy[0], "limit": limit},
                    ),
                    headers={"Retry-After": str(retry_after)},
                )
                response.headers["X-Request-ID"] = request.state.request_id
                response.headers["X-Trace-ID"] = request.state.trace_id
                return response
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["X-Trace-ID"] = request.state.trace_id
    elapsed_ms = (perf_counter() - started_at) * 1000
    metrics_registry.observe(
        "qcopilot_request_latency_ms",
        elapsed_ms,
        labels={"method": request.method, "path": metric_path, "status": str(response.status_code)},
    )
    _record_http_response(request.method, metric_path, response.status_code)
    if response.status_code >= 500:
        metrics_registry.inc(
            "qcopilot_request_errors_total",
            labels={"method": request.method, "path": metric_path},
        )
    response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.1f}"
    if elapsed_ms >= runtime_settings.slow_request_threshold_ms:
        logger.warning(
            "slow request method=%s path=%s status=%s elapsed_ms=%.1f request_id=%s trace_id=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            request.state.request_id,
            request.state.trace_id,
        )
    return response


def _rate_limit_policy(path: str, runtime_settings=app_settings) -> tuple[str, int] | None:
    """Return the limiter bucket and limit for an API path."""

    if path in {
        "/health",
        "/ready",
        "/capability",
        "/api/v1/capability",
        "/api/v1/runtime-contract",
    }:
        return None
    if "/auth/login" in path or "/auth/refresh" in path:
        return "auth", runtime_settings.rate_limit_auth_requests_per_window
    if any(segment in path for segment in ("/copilot", "/agent", "/workflows")):
        return "agent", runtime_settings.rate_limit_agent_requests_per_window
    if path.startswith(runtime_settings.api_prefix):
        return "api", runtime_settings.rate_limit_requests_per_window
    return None


async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.status_code,
        content=error_payload(request, exc.code, exc.message, exc.detail),
    )


async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422, content=error_payload(request, 42200, "validation error", exc.errors())
    )


async def health() -> dict[str, str]:
    return {"status": "ok", "service": "qcopilot-backend"}


def readiness(request: Request):
    active_container = getattr(request.app.state, "container", container)
    snapshot = active_container.platform_readiness.snapshot()
    return JSONResponse(
        status_code=200 if snapshot["status"] == "ready" else 503,
        content=snapshot,
    )


def capabilities(request: Request):
    active_container = getattr(request.app.state, "container", container)
    runtime_settings = active_container.settings
    capability_header = request.headers.get("X-QCopilot-Capability-Token")
    if runtime_settings.is_production_runtime and not runtime_settings.capability_token:
        return JSONResponse(
            status_code=503,
            content=error_payload(request, 50312, "capability token is not configured"),
        )
    if runtime_settings.capability_token and capability_header != runtime_settings.capability_token:
        return JSONResponse(
            status_code=401,
            content=error_payload(request, 40101, "capability token required"),
        )
    return active_container.platform_readiness.capabilities()


def runtime_contract(request: Request):
    return success(
        request,
        {
            "version": "conversation-snapshot-v1",
            "conversation_snapshot": True,
        },
    )


def metrics(request: Request):
    active_container = getattr(request.app.state, "container", container)
    settings = active_container.settings
    token = request.headers.get("X-QCopilot-Capability-Token")
    if not token:
        authorization = request.headers.get("Authorization", "")
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
    if settings.is_production_runtime and (
        not settings.capability_token or token != settings.capability_token
    ):
        return JSONResponse(
            status_code=401,
            content=error_payload(request, 40102, "metrics token required"),
        )
    from starlette.responses import PlainTextResponse

    return PlainTextResponse(
        metrics_registry.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )

def create_app(app_container=None) -> FastAPI:
    """Create an HTTP application from an explicit dependency container."""

    active_container = app_container or container
    application = FastAPI(
        title="QCopilot Backend",
        version="0.1.0",
        description="QCopilot production-oriented FastAPI API and runtime services",
        lifespan=lifespan,
    )
    application.state.container = active_container
    runtime_settings = active_container.settings
    application.add_middleware(
        CORSMiddleware,
        allow_origins=runtime_settings.allowed_frontend_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(
        RequestBodyLimitMiddleware,
        max_body_size=runtime_settings.request_max_body_size_bytes,
    )
    application.middleware("http")(request_id_middleware)
    application.add_exception_handler(AppError, app_error_handler)
    application.add_exception_handler(RequestValidationError, validation_error_handler)
    application.add_api_route(
        "/health", health, methods=["GET"], tags=["system"], summary="Health check"
    )
    application.add_api_route(
        "/ready",
        readiness,
        methods=["GET"],
        tags=["system"],
        summary="Workflow production readiness",
    )
    application.add_api_route(
        "/api/v1/capability",
        capabilities,
        methods=["GET"],
        include_in_schema=False,
    )
    application.add_api_route(
        "/capability",
        capabilities,
        methods=["GET"],
        tags=["system"],
        summary="Scoped runtime capabilities",
    )
    application.add_api_route(
        "/api/v1/runtime-contract",
        runtime_contract,
        methods=["GET"],
        tags=["system"],
        summary="Frontend runtime contract",
    )
    application.add_api_route(
        "/metrics",
        metrics,
        methods=["GET"],
        include_in_schema=False,
    )
    application.include_router(api_router)
    return application


app = create_app(container)
