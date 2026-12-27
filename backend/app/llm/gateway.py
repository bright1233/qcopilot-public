import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings
from app.llm.context import get_llm_call_context
from app.llm.exceptions import LLMProviderError, LLMStructuredOutputError
from app.llm.models import LLMMessage, LLMRequest, LLMResponse, LLMStreamChunk
from app.llm.providers.base import BaseLLMProvider
from app.llm.providers.deepseek import DeepSeekProvider
from app.llm.providers.mock import MockLLMProvider
from app.llm.providers.qwen import QwenProvider
from app.llm.retry import RETRYABLE_ERRORS, with_retry
from app.llm.router import ModelRouter

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMGateway:
    """The only service boundary through which agent code talks to a model."""

    def __init__(
        self,
        providers: dict[str, BaseLLMProvider] | None = None,
        *,
        max_retries: int | None = None,
        fallback_enabled: bool | None = None,
        model_router: ModelRouter | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.providers = providers or {
            "mock": MockLLMProvider(),
            "deepseek": DeepSeekProvider(self.settings),
            "qwen": QwenProvider(self.settings),
        }
        self.max_retries = self.settings.llm_max_retries if max_retries is None else max_retries
        self.fallback_enabled = (
            self.settings.llm_fallback_enabled if fallback_enabled is None else fallback_enabled
        )
        self.real_fallback_enabled = (
            self.settings.llm_real_fallback_enabled
            if fallback_enabled is None
            else fallback_enabled
        )
        self.model_router = model_router or ModelRouter(self.settings)

    def get_provider(self, name: str | None) -> BaseLLMProvider:
        requested = name or "mock"
        provider = self.providers.get(requested)
        if provider is None:
            raise LLMProviderError(f"Unknown LLM provider: {requested}")
        if not provider.is_configured and self.fallback_enabled:
            return self.providers["mock"]
        return provider

    def _provider_order(self, request: LLMRequest) -> list[BaseLLMProvider]:
        selection = self.model_router.select(request.role)
        mode = self.settings.llm_mode.lower()
        allow_mock_fallback = request.metadata.get(
            "allow_mock_fallback", not self.settings.is_production_runtime
        )
        if mode == "mock":
            if self.settings.is_production_runtime:
                raise LLMProviderError("生产运行模式禁止使用 Mock LLM Provider")
            mock_provider = self.providers.get("mock")
            if mock_provider is not None:
                return [mock_provider]
            # A caller may inject a purpose-built provider for unit tests or
            # an isolated runtime.  Do not discard that explicit provider
            # merely because the process-wide mode is mock.
            if request.provider and request.provider in self.providers:
                return [self.providers[request.provider]]
            raise LLMProviderError("Mock LLM Provider 未注册")
        names = [request.provider or selection.provider]
        if self.real_fallback_enabled or (
            self.fallback_enabled and not self.settings.is_production_runtime
        ):
            names.append(selection.fallback_provider)
        if self.fallback_enabled and not self.settings.is_production_runtime:
            names.append("mock")
        if not allow_mock_fallback:
            names = [name for name in names if name != "mock"]
        if mode == "real":
            names = [name for name in names if name != "mock"]
        result: list[BaseLLMProvider] = []
        for name in dict.fromkeys(names):
            provider = self.providers.get(name)
            if provider is None or (name != "mock" and not provider.is_configured):
                continue
            result.append(provider)
        return result

    def _request_timeout(self, role: str) -> float:
        if role == "router":
            return self.settings.llm_router_timeout_seconds
        return self.settings.llm_timeout_seconds

    @staticmethod
    def _log_call(
        request: LLMRequest,
        provider: BaseLLMProvider,
        *,
        started: float,
        status: str,
        retry_count: int = 0,
        fallback_from: str | None = None,
        response: LLMResponse | None = None,
        error: Exception | None = None,
    ) -> None:
        context = get_llm_call_context()
        sink = context.get("sink")
        if not callable(sink):
            return
        usage = response.usage if response else None
        sink(
            {
                "task_id": context.get("task_id"),
                "agent_run_id": context.get("agent_run_id"),
                "role": request.role,
                "provider": provider.name,
                "model": response.model if response else request.model,
                "request_id": request.metadata.get("request_id"),
                "planning_request_id": request.metadata.get("planning_request_id"),
                "prompt_version": request.metadata.get("prompt_version"),
                "temperature": request.temperature,
                "max_tokens": request.max_tokens,
                "input_token_count": usage.input_tokens if usage else None,
                "output_token_count": usage.output_tokens if usage else None,
                "total_token_count": usage.total_tokens if usage else None,
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "status": status,
                "fallback_from": fallback_from,
                "retry_count": retry_count,
                "error_type": type(error).__name__ if error else None,
                "error_message": str(error)[:500] if error else None,
            }
        )

    async def chat(self, request: LLMRequest) -> LLMResponse:
        last_error: Exception | None = None
        providers = self._provider_order(request)
        if not providers:
            raise LLMProviderError("No LLM provider available")
        for index, provider in enumerate(providers):
            provider_request = request.model_copy(
                update={
                    "provider": provider.name,
                    "model": request.model
                    or self.model_router.model_for(request.role, provider.name),
                    "metadata": {
                        **request.metadata,
                        "timeout_seconds": request.metadata.get(
                            "timeout_seconds", self._request_timeout(request.role)
                        ),
                    },
                }
            )
            started = time.perf_counter()
            retry_count = 0
            try:
                async def call_provider(
                    current_provider: BaseLLMProvider = provider,
                    current_request: LLMRequest = provider_request,
                ) -> LLMResponse:
                    return await current_provider.chat(current_request)

                def on_retry(_attempt: int, _error: Exception) -> None:
                    nonlocal retry_count
                    retry_count += 1

                response = await with_retry(
                    call_provider, max_retries=self.max_retries, on_retry=on_retry
                )
                if not (response.content or "").strip() and not response.tool_calls:
                    raise LLMProviderError(
                        f"{provider.name} returned empty content without tool calls"
                    )
                response.metadata.setdefault("gateway", {})
                response.metadata["gateway"].update(
                    {
                        "primary_provider": request.provider or provider.name,
                        "fallback_used": index > 0,
                        "mock_fallback_allowed": request.metadata.get(
                            "allow_mock_fallback", True
                        ),
                        "latency_ms": round((time.perf_counter() - started) * 1000),
                    }
                )
                self._log_call(
                    request,
                    provider,
                    started=started,
                    status="completed",
                    retry_count=retry_count,
                    fallback_from=providers[index - 1].name if index else None,
                    response=response,
                )
                return response
            except Exception as exc:
                last_error = exc
                self._log_call(
                    request,
                    provider,
                    started=started,
                    status="failed",
                    retry_count=retry_count,
                    fallback_from=providers[index - 1].name if index else None,
                    error=exc,
                )
                logger.warning(
                    "llm_call_failed provider=%s role=%s fallback=%s error_type=%s",
                    provider.name,
                    request.role,
                    index > 0,
                    type(exc).__name__,
                )
                is_last_provider = index == len(providers) - 1
                if is_last_provider:
                    raise
        raise LLMProviderError("No LLM provider available") from last_error

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
        providers = self._provider_order(request)
        if not providers:
            raise LLMProviderError("No LLM provider available")
        for index, provider in enumerate(providers):
            provider_request = request.model_copy(
                update={
                    "provider": provider.name,
                    "model": request.model
                    or self.model_router.model_for(request.role, provider.name),
                    "stream": True,
                    "metadata": {
                        **request.metadata,
                        "timeout_seconds": request.metadata.get(
                            "timeout_seconds", self._request_timeout(request.role)
                        ),
                    },
                }
            )
            started = time.perf_counter()
            retry_count = 0
            emitted = False
            has_payload = False
            while True:
                try:
                    async for chunk in provider.stream(provider_request):
                        emitted = True
                        if (chunk.content or "").strip() or chunk.tool_calls:
                            has_payload = True
                        if index > 0:
                            chunk.metadata["fallback_used"] = True
                        yield chunk
                    if not has_payload:
                        raise LLMProviderError(
                            f"{provider.name} returned an empty stream without content"
                        )
                    self._log_call(
                        request,
                        provider,
                        started=started,
                        status="completed",
                        retry_count=retry_count,
                        fallback_from=providers[index - 1].name if index else None,
                    )
                    return
                except Exception as exc:
                    if (
                        not emitted
                        and isinstance(exc, RETRYABLE_ERRORS)
                        and retry_count < self.max_retries
                    ):
                        retry_count += 1
                        await asyncio.sleep(0.05 * (2 ** (retry_count - 1)))
                        continue
                    self._log_call(
                        request,
                        provider,
                        started=started,
                        status="failed",
                        retry_count=retry_count,
                        fallback_from=providers[index - 1].name if index else None,
                        error=exc,
                    )
                    is_last_provider = index == len(providers) - 1
                    if has_payload or is_last_provider:
                        raise
                    logger.warning(
                        "llm_stream_fallback primary=%s fallback=%s",
                        provider.name,
                        providers[index + 1].name,
                    )
                    break

    async def structured(self, request: LLMRequest, schema: type[T]) -> T:
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        structured_instruction = LLMMessage(
            role="system",
            content=(
                "必须返回完整的 JSON 对象，并严格遵守以下 JSON Schema。不得省略 required 字段；"
                "没有业务值的字段使用 Schema 允许的空值、空数组、空对象或 false。"
                "不要输出解释文字。\n"
                f"JSON Schema：{schema_json}"
            ),
        )
        response = await self.chat(
            request.model_copy(
                update={
                    "messages": [*request.messages, structured_instruction],
                    "structured_output": schema.model_json_schema(),
                }
            )
        )
        value = response.content or ""
        try:
            parsed = json.loads(self._extract_json(value))
            return schema.model_validate(parsed)
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            raise LLMStructuredOutputError(
                f"Provider returned invalid structured output for {schema.__name__}"
            ) from exc

    @staticmethod
    def _extract_json(value: str) -> str:
        stripped = value.strip()
        if stripped.startswith("```"):
            lines = stripped.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            stripped = "\n".join(lines).strip()
        start = stripped.find("{")
        end = stripped.rfind("}")
        return stripped[start : end + 1] if start >= 0 and end > start else stripped


llm_gateway = LLMGateway()
