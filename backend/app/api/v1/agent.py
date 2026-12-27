import time
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.agent.orchestrator import copilot_orchestrator
from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.core.response import success
from app.llm.models import LLMMessage, LLMRequest
from app.llm.router import ModelRouter
from app.repositories.factory import runtime_repository
from app.tools.registry import build_default_registry

router = APIRouter()


def __getattr__(name: str) -> Any:
    """Compatibility view for legacy tests/plugins without a module singleton."""

    if name == "settings":
        return get_settings()
    raise AttributeError(name)


class ModelTestRequest(BaseModel):
    provider: Literal["mock", "deepseek", "qwen"]
    role: Literal["router", "planner", "chat", "synthesizer", "tool_reasoner"] = "chat"


def _provider_config(provider: Any) -> dict[str, Any]:
    return {
        "name": provider.name,
        "configured": provider.is_configured,
        "base_url": provider.base_url,
    }


def _visible_providers() -> list[Any]:
    settings = get_settings()
    providers = copilot_orchestrator.gateway.providers.values()
    if settings.is_production_runtime:
        return [provider for provider in providers if provider.name != "mock"]
    return list(providers)


def _public_selection(selection: Any) -> dict[str, Any]:
    settings = get_settings()
    payload = selection.model_dump()
    if settings.is_production_runtime and payload.get("fallback_provider") == "mock":
        payload["fallback_provider"] = None
        payload["fallback_model"] = None
    return payload


@router.get("/models/providers", summary="List available model providers")
async def list_model_providers(request: Request):
    settings = get_settings()
    return success(
        request,
        {
            "providers": [
                _provider_config(provider)
                for provider in _visible_providers()
            ],
            "fallback_provider": settings.fallback_provider,
        },
    )


@router.get("/models/config", summary="Get non-secret model configuration")
async def get_model_config(request: Request):
    settings = get_settings()
    router_config = ModelRouter()
    roles = ["router", "planner", "chat", "synthesizer", "tool_reasoner"]
    selections = {
        role: router_config.select(role) for role in roles  # type: ignore[arg-type]
    }
    return success(
        request,
        {
            "providers": [
                {
                        "name": provider.name,
                    "configured": provider.is_configured,
                    "base_url": provider.base_url,
                    "api_key_configured": provider.is_configured,
                }
                for provider in _visible_providers()
            ],
            "roles": {role: _public_selection(selection) for role, selection in selections.items()},
            "retry": {
                "max_retries": settings.llm_max_retries,
                "fallback_enabled": settings.llm_fallback_enabled,
            },
        },
    )


@router.post("/models/test", summary="Test one configured model provider")
async def test_model_provider(payload: ModelTestRequest, request: Request):
    settings = get_settings()
    if settings.is_production_runtime and payload.provider == "mock":
        raise HTTPException(status_code=403, detail="Mock provider is disabled in production")
    try:
        provider = copilot_orchestrator.gateway.providers[payload.provider]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="model provider not found") from exc
    model = ModelRouter().model_for(payload.role, payload.provider)  # type: ignore[arg-type]
    if not provider.is_configured:
        return success(
            request,
            {
                "provider": payload.provider,
                "model": model or "mock-model",
                "status": "PASS" if payload.provider == "mock" else "SKIPPED_NO_API_KEY",
                "reachable": payload.provider == "mock",
                "latency_ms": 0,
                "reason": "未配置 API Key，当前使用 MockProvider。"
                if payload.provider != "mock"
                else "MockProvider 可用。",
            },
        )

    started = time.perf_counter()
    try:
        response = await provider.chat(
            LLMRequest(
                role=payload.role,
                provider=payload.provider,
                model=model,
                messages=[LLMMessage(role="user", content="Reply with OK.")],
                max_tokens=8,
            )
        )
        if not (response.content or "").strip() and not response.tool_calls:
            return success(
                request,
                {
                    "provider": response.provider,
                    "model": response.model,
                    "status": "FAILED_EMPTY_CONTENT",
                    "reachable": True,
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                    "reason": "provider returned empty content",
                },
            )
        return success(
            request,
            {
                "provider": response.provider,
                "model": response.model,
                "status": "PASS",
                "reachable": True,
                "latency_ms": round((time.perf_counter() - started) * 1000),
            },
        )
    except Exception as exc:
        return success(
            request,
            {
                "provider": payload.provider,
                "model": model or "",
                "status": "FAILED",
                "reachable": False,
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "reason": type(exc).__name__,
            },
        )


@router.get("/tools", summary="List agent tools")
async def list_agent_tools(request: Request):
    definitions = [item.model_dump() for item in build_default_registry().list()]
    return success(request, {"items": definitions})


@router.get("/tools/{tool_name:path}", summary="Get one agent tool")
async def get_agent_tool(tool_name: str, request: Request):
    registry = build_default_registry()
    try:
        definition = registry.get(tool_name).definition
    except KeyError as exc:
        raise NotFoundError("tool not found", {"tool_name": tool_name}) from exc
    return success(request, definition.model_dump())


@router.get("/tasks/{task_id}/plan", summary="Get the validated task plan")
async def get_task_plan(task_id: str, request: Request):
    task = runtime_repository.get_task(task_id)
    if not task:
        raise NotFoundError("task not found", {"task_id": task_id})
    return success(
        request,
        {
            "task_id": task_id,
            "status": task.get("status"),
            "plan": task.get("plan"),
            "route": task.get("route"),
            "waiting_user": task.get("status") == "waiting_user",
        },
    )
