import asyncio
import json
from collections.abc import AsyncIterator

from app.llm.models import (
    LLMRequest,
    LLMResponse,
    LLMStreamChunk,
    LLMUsage,
    json_content,
)
from app.llm.providers.base import BaseLLMProvider


class MockLLMProvider(BaseLLMProvider):
    name = "mock"

    def __init__(self) -> None:
        super().__init__(api_key="mock", base_url="mock://local")

    @property
    def is_configured(self) -> bool:
        return True

    def _content(self, request: LLMRequest) -> str:
        configured = request.metadata.get("mock_response")
        if configured is None:
            configured = request.metadata.get("mock_route_result")
        if configured is None:
            configured = request.metadata.get("mock_plan_result")
        if configured is not None:
            return json_content(configured)
        if request.structured_output:
            return json.dumps({}, ensure_ascii=False)
        last_user = next(
            (message.content for message in reversed(request.messages) if message.role == "user"),
            "",
        )
        if request.role == "chat":
            return f"这是 MockProvider 的回答：{last_user}".strip()
        return "{}"

    async def chat(self, request: LLMRequest) -> LLMResponse:
        await asyncio.sleep(0)
        content = self._content(request)
        return LLMResponse(
            provider=self.name,
            model=request.model or "mock-model",
            content=content,
            finish_reason="stop",
            usage=LLMUsage(input_tokens=None, output_tokens=None, total_tokens=None),
            latency_ms=0,
            metadata={"mock": True},
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
        content = self._content(request)
        for part in [content[index : index + 24] for index in range(0, len(content), 24)]:
            await asyncio.sleep(0)
            yield LLMStreamChunk(
                provider=self.name,
                model=request.model or "mock-model",
                content=part,
                metadata={"mock": True},
            )
        yield LLMStreamChunk(
            provider=self.name,
            model=request.model or "mock-model",
            finish_reason="stop",
            metadata={"mock": True},
        )
