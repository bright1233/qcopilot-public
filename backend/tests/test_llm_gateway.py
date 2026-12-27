import json

import pytest
from pydantic import BaseModel

from app.core.config import settings
from app.llm.context import llm_call_context
from app.llm.exceptions import LLMUnavailableError
from app.llm.gateway import LLMGateway
from app.llm.models import LLMMessage, LLMRequest, LLMResponse, LLMStreamChunk
from app.llm.providers.base import BaseLLMProvider
from app.llm.providers.deepseek import DeepSeekProvider
from app.llm.providers.mock import MockLLMProvider
from app.llm.router import ModelRouter, ModelSelection


class MockRoute(BaseModel):
    intent: str


@pytest.mark.asyncio
async def test_mock_provider_chat_and_stream() -> None:
    gateway = LLMGateway(providers={"mock": MockLLMProvider()})
    request = LLMRequest(role="chat", messages=[LLMMessage(role="user", content="你好")])

    response = await gateway.chat(request)
    assert response.provider == "mock"
    assert "你好" in (response.content or "")

    chunks = [chunk async for chunk in gateway.stream(request)]
    assert "".join(chunk.content or "" for chunk in chunks).startswith("这是 MockProvider")


@pytest.mark.asyncio
async def test_gateway_structured_output() -> None:
    gateway = LLMGateway(providers={"mock": MockLLMProvider()})
    request = LLMRequest(
        role="router",
        messages=[LLMMessage(role="user", content="route")],
        metadata={"mock_response": {"intent": "general_chat"}},
    )
    result = await gateway.structured(request, MockRoute)
    assert result.intent == "general_chat"


@pytest.mark.asyncio
async def test_gateway_logs_planning_request_id() -> None:
    events: list[dict] = []
    gateway = LLMGateway(providers={"mock": MockLLMProvider()})
    request = LLMRequest(
        role="planner",
        messages=[LLMMessage(role="user", content="plan")],
        metadata={"planning_request_id": "planning_test_001"},
    )
    with llm_call_context(sink=events.append):
        await gateway.chat(request)

    assert events and events[0]["planning_request_id"] == "planning_test_001"


def test_openai_compatible_structured_payload_uses_json_object() -> None:
    request = LLMRequest(
        role="router",
        messages=[LLMMessage(role="user", content="请以 json 格式输出")],
        structured_output={"type": "object", "properties": {"intent": {"type": "string"}}},
    )
    payload = DeepSeekProvider()._payload(request, stream=False)

    assert payload["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_unconfigured_provider_falls_back_to_mock() -> None:
    class Unconfigured(MockLLMProvider):
        name = "deepseek"

        @property
        def is_configured(self) -> bool:
            return False

    gateway = LLMGateway(
        providers={"deepseek": Unconfigured(), "mock": MockLLMProvider()}, fallback_enabled=True
    )
    response = await gateway.chat(
        LLMRequest(
            role="chat",
            provider="deepseek",
            messages=[LLMMessage(role="user", content="fallback")],
        )
    )
    assert response.provider == "mock"


def test_structured_json_extractor_accepts_fenced_json() -> None:
    value = LLMGateway._extract_json("```json\n{\"intent\": \"chat\"}\n```")
    assert json.loads(value)["intent"] == "chat"


def test_model_router_uses_role_configuration() -> None:
    router = ModelRouter()
    selection = router.select("planner")
    assert selection.role == "planner"
    assert selection.provider == "deepseek"
    assert selection.fallback_provider == "mock"


@pytest.mark.asyncio
async def test_gateway_retries_retryable_provider_error() -> None:
    class FlakyProvider(BaseLLMProvider):
        name = "flaky"

        def __init__(self) -> None:
            super().__init__(api_key="configured", base_url="test://local")
            self.calls = 0

        async def chat(self, request: LLMRequest) -> LLMResponse:
            self.calls += 1
            if self.calls == 1:
                raise LLMUnavailableError("temporary")
            return LLMResponse(provider=self.name, model="test", content="ok")

        async def stream(self, request: LLMRequest):
            yield LLMStreamChunk(provider=self.name, model="test", content="ok")

    provider = FlakyProvider()
    gateway = LLMGateway(providers={"flaky": provider}, max_retries=1, fallback_enabled=False)
    response = await gateway.chat(
        LLMRequest(
            role="chat", provider="flaky", messages=[LLMMessage(role="user", content="hi")]
        )
    )
    assert response.content == "ok"
    assert provider.calls == 2


@pytest.mark.asyncio
async def test_gateway_retries_stream_before_first_chunk() -> None:
    class FlakyStreamProvider(BaseLLMProvider):
        name = "flaky-stream"

        def __init__(self) -> None:
            super().__init__(api_key="configured", base_url="test://local")
            self.calls = 0

        async def chat(self, request: LLMRequest) -> LLMResponse:
            return LLMResponse(provider=self.name, model="test", content="ok")

        async def stream(self, request: LLMRequest):
            self.calls += 1
            if self.calls == 1:
                raise LLMUnavailableError("temporary stream failure")
            yield LLMStreamChunk(provider=self.name, model="test", content="ok")

    provider = FlakyStreamProvider()
    gateway = LLMGateway(providers={provider.name: provider}, max_retries=1, fallback_enabled=False)
    chunks = [
        chunk
        async for chunk in gateway.stream(
            LLMRequest(
                role="chat",
                provider=provider.name,
                messages=[LLMMessage(role="user", content="hi")],
            )
        )
    ]
    assert "".join(chunk.content or "" for chunk in chunks) == "ok"
    assert provider.calls == 2


@pytest.mark.asyncio
async def test_gateway_fails_over_when_provider_returns_empty_content(monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_mode", "real")
    class EmptyProvider(BaseLLMProvider):
        name = "empty"

        def __init__(self) -> None:
            super().__init__(api_key="configured", base_url="test://local")

        async def chat(self, request: LLMRequest) -> LLMResponse:
            return LLMResponse(provider=self.name, model="empty-model", content="")

        async def stream(self, request: LLMRequest):
            yield LLMStreamChunk(
                provider=self.name, model="empty-model", content=None, finish_reason="stop"
            )

    class GoodProvider(EmptyProvider):
        name = "good"

        async def chat(self, request: LLMRequest) -> LLMResponse:
            return LLMResponse(provider=self.name, model="good-model", content="ok")

        async def stream(self, request: LLMRequest):
            yield LLMStreamChunk(provider=self.name, model="good-model", content="ok")

    class Route:
        def select(self, role: str) -> ModelSelection:
            return ModelSelection(
                role=role, provider="empty", model="empty-model", fallback_provider="good"
            )

        def model_for(self, role: str, provider: str) -> str:
            return f"{provider}-model"

    gateway = LLMGateway(
        providers={"empty": EmptyProvider(), "good": GoodProvider()},
        fallback_enabled=True,
        model_router=Route(),
    )
    request = LLMRequest(role="chat", messages=[LLMMessage(role="user", content="hi")])

    response = await gateway.chat(request)
    assert response.provider == "good"
    chunks = [chunk async for chunk in gateway.stream(request)]
    assert "".join(chunk.content or "" for chunk in chunks) == "ok"
