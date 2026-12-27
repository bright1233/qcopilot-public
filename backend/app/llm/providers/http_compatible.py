import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.llm.exceptions import (
    LLMAuthenticationError,
    LLMConnectionError,
    LLMInvalidResponseError,
    LLMProviderError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.llm.models import (
    LLMRequest,
    LLMResponse,
    LLMStreamChunk,
    LLMToolCall,
    LLMUsage,
    compact_messages,
)
from app.llm.providers.base import BaseLLMProvider


def _is_transport_disconnect(error: Exception) -> bool:
    """Recognize provider stream disconnects across anyio/httpcore versions."""

    return type(error).__name__ in {
        "EndOfStream",
        "RemoteProtocolError",
        "ReadError",
        "WriteError",
        "ConnectError",
    }


class OpenAICompatibleProvider(BaseLLMProvider):
    """Small dependency-light adapter for OpenAI-compatible chat endpoints."""

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.base_url)

    def _endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return f"{self.base_url}/chat/completions"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    def _payload(self, request: LLMRequest, *, stream: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": compact_messages(request.messages),
            "stream": stream,
        }
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if request.tools:
            payload["tools"] = request.tools
        if request.tool_choice is not None:
            payload["tool_choice"] = request.tool_choice
        if request.structured_output:
            # DashScope's OpenAI-compatible endpoint accepts JSON Object mode.
            # The returned JSON is still validated against the Pydantic schema
            # by LLMGateway after the provider response is received.
            payload["response_format"] = {"type": "json_object"}
        return payload

    @staticmethod
    def _usage(value: dict[str, Any] | None) -> LLMUsage | None:
        if not value:
            return None
        return LLMUsage(
            input_tokens=value.get("prompt_tokens", value.get("input_tokens")),
            output_tokens=value.get("completion_tokens", value.get("output_tokens")),
            total_tokens=value.get("total_tokens"),
            cached_tokens=(value.get("prompt_tokens_details") or {}).get("cached_tokens"),
        )

    @staticmethod
    def _tool_calls(value: list[dict[str, Any]] | None) -> list[LLMToolCall]:
        calls: list[LLMToolCall] = []
        for item in value or []:
            function = item.get("function") or {}
            arguments = function.get("arguments", {})
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except json.JSONDecodeError:
                    arguments = {"raw": arguments}
            calls.append(
                LLMToolCall(
                    id=item.get("id", "tool_call"),
                    name=function.get("name", ""),
                    arguments=arguments if isinstance(arguments, dict) else {},
                )
            )
        return calls

    def _raise_for_status(self, response: httpx.Response) -> None:
        if response.status_code in {401, 403}:
            raise LLMAuthenticationError(f"{self.name} authentication failed")
        if response.status_code == 429:
            raise LLMRateLimitError(f"{self.name} rate limited")
        if response.status_code == 408 or 500 <= response.status_code < 600:
            raise LLMUnavailableError(f"{self.name} temporarily unavailable")
        if response.status_code >= 400:
            raise LLMProviderError(f"{self.name} returned HTTP {response.status_code}")

    async def chat(self, request: LLMRequest) -> LLMResponse:
        if not self.is_configured:
            raise LLMUnavailableError(f"{self.name} is not configured")
        started = time.perf_counter()
        try:
            timeout = request.metadata.get("timeout_seconds", 60.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    self._endpoint(),
                    headers=self._headers(),
                    json=self._payload(request, stream=False),
                )
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"{self.name} request timed out") from exc
        except httpx.HTTPError as exc:
            raise LLMConnectionError(f"{self.name} request failed") from exc
        except Exception as exc:
            if _is_transport_disconnect(exc):
                raise LLMConnectionError(f"{self.name} connection closed unexpectedly") from exc
            raise
        self._raise_for_status(response)
        try:
            body = response.json()
            choice = (body.get("choices") or [{}])[0]
            message = choice.get("message") or {}
        except (ValueError, TypeError) as exc:
            raise LLMInvalidResponseError(f"{self.name} returned invalid JSON") from exc
        return LLMResponse(
            provider=self.name,
            model=body.get("model") or request.model or "",
            content=message.get("content"),
            tool_calls=self._tool_calls(message.get("tool_calls")),
            finish_reason=choice.get("finish_reason"),
            usage=self._usage(body.get("usage")),
            latency_ms=round((time.perf_counter() - started) * 1000),
            raw_id=body.get("id"),
            metadata={"provider_response": {"service_tier": body.get("service_tier")}},
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
        if not self.is_configured:
            raise LLMUnavailableError(f"{self.name} is not configured")
        try:
            timeout = request.metadata.get("timeout_seconds", 60.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "POST",
                    self._endpoint(),
                    headers=self._headers(),
                    json=self._payload(request, stream=True),
                ) as response:
                    self._raise_for_status(response)
                    async for line in response.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        value = line[6:]
                        if value == "[DONE]":
                            break
                        try:
                            body = json.loads(value)
                            choice = (body.get("choices") or [{}])[0]
                            delta = choice.get("delta") or {}
                        except (ValueError, TypeError) as exc:
                            raise LLMInvalidResponseError(
                                f"{self.name} returned invalid stream JSON"
                            ) from exc
                        yield LLMStreamChunk(
                            provider=self.name,
                            model=body.get("model") or request.model or "",
                            content=delta.get("content"),
                            tool_calls=self._tool_calls(delta.get("tool_calls")),
                            finish_reason=choice.get("finish_reason"),
                            usage=self._usage(body.get("usage")),
                        )
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"{self.name} stream timed out") from exc
        except httpx.HTTPError as exc:
            raise LLMConnectionError(f"{self.name} stream failed") from exc
        except Exception as exc:
            if _is_transport_disconnect(exc):
                raise LLMConnectionError(f"{self.name} stream closed unexpectedly") from exc
            raise
