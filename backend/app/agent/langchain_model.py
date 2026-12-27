"""LangChain chat-model adapter for the existing provider-neutral LLMGateway."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import ConfigDict, PrivateAttr

from app.llm.gateway import LLMGateway
from app.llm.models import LLMMessage, LLMRequest


class GatewayChatModel(BaseChatModel):
    """Expose LLMGateway as a LangChain model, including tool-call round trips."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    role: str = "tool_reasoner"
    max_tokens: int | None = None
    temperature: float | None = 0.0
    _gateway: LLMGateway = PrivateAttr()
    _call_metadata: dict[str, Any] = PrivateAttr(default_factory=dict)
    _usage_recorder: Any = PrivateAttr(default=None)

    def __init__(
        self,
        gateway: LLMGateway,
        *,
        role: str = "tool_reasoner",
        call_metadata: dict[str, Any] | None = None,
        usage_recorder: Any = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(role=role, **kwargs)
        self._gateway = gateway
        self._call_metadata = dict(call_metadata or {})
        self._usage_recorder = usage_recorder

    @property
    def _llm_type(self) -> str:
        return "qcopilot-llm-gateway"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {"role": self.role, "gateway": type(self._gateway).__name__}

    def bind_tools(
        self,
        tools: Sequence[Any],
        *,
        tool_choice: str | dict[str, Any] | None = None,
        **kwargs: Any,
    ):
        """Bind OpenAI-compatible tool schemas while keeping execution local."""

        converted = [convert_to_openai_tool(tool) for tool in tools]
        # langchain-core's with_structured_output() requests tool_choice="any".
        # Qwen/DeepSeek-compatible endpoints accept "required" or a specific
        # function choice, but reject the Anthropic-style "any" value.
        normalized_choice = tool_choice
        if tool_choice == "any":
            if len(converted) == 1:
                function = converted[0].get("function", {})
                name = function.get("name") or converted[0].get("name")
                normalized_choice = (
                    {"type": "function", "function": {"name": name}}
                    if name
                    else "required"
                )
            else:
                normalized_choice = "required"
        return self.bind(tools=converted, tool_choice=normalized_choice, **kwargs)

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        request = LLMRequest(
            role=self.role,
            messages=[self._to_gateway_message(message) for message in messages],
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            tools=kwargs.get("tools"),
            tool_choice=kwargs.get("tool_choice"),
            metadata={**self._call_metadata, "stop": stop or []},
        )
        response = await self._gateway.chat(request)
        if self._usage_recorder is not None:
            usage = response.usage
            self._usage_recorder(
                input_tokens=usage.input_tokens or 0 if usage else 0,
                output_tokens=usage.output_tokens or 0 if usage else 0,
            )
        tool_calls = [
            {
                "id": call.id,
                "name": call.name,
                "args": call.arguments,
                "type": "tool_call",
            }
            for call in response.tool_calls
        ]
        usage_metadata = None
        if response.usage and (
            response.usage.input_tokens is not None or response.usage.output_tokens is not None
        ):
            input_tokens = response.usage.input_tokens or 0
            output_tokens = response.usage.output_tokens or 0
            usage_metadata = {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": response.usage.total_tokens or input_tokens + output_tokens,
            }
        message = AIMessage(
            content=response.content or "",
            tool_calls=tool_calls,
            usage_metadata=usage_metadata,
            response_metadata={
                "provider": response.provider,
                "model": response.model,
                "finish_reason": response.finish_reason,
                "latency_ms": response.latency_ms,
            },
            id=response.raw_id,
        )
        return ChatResult(
            generations=[ChatGeneration(message=message)],
            llm_output={
                "model_name": response.model,
                "provider": response.provider,
                "token_usage": usage_metadata,
            },
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self._agenerate(messages, stop, run_manager, **kwargs))
        raise RuntimeError("GatewayChatModel synchronous invoke cannot run inside an event loop")

    @staticmethod
    def _to_gateway_message(message: BaseMessage) -> LLMMessage:
        if isinstance(message, SystemMessage):
            return LLMMessage(role="system", content=GatewayChatModel._text(message.content))
        if isinstance(message, HumanMessage):
            return LLMMessage(role="user", content=GatewayChatModel._text(message.content))
        if isinstance(message, ToolMessage):
            return LLMMessage(
                role="tool",
                content=GatewayChatModel._text(message.content),
                name=message.name,
                tool_call_id=message.tool_call_id,
            )
        if isinstance(message, AIMessage):
            calls = [
                {
                    "id": call.get("id"),
                    "type": "function",
                    "function": {
                        "name": call.get("name"),
                        "arguments": json.dumps(
                            call.get("args", {}), ensure_ascii=False, separators=(",", ":")
                        ),
                    },
                }
                for call in message.tool_calls
            ]
            return LLMMessage(
                role="assistant",
                content=GatewayChatModel._text(message.content),
                tool_calls=calls or None,
            )
        raise TypeError(f"unsupported LangChain message type: {type(message).__name__}")

    @staticmethod
    def _text(content: Any) -> str:
        if isinstance(content, str):
            return content
        return json.dumps(content, ensure_ascii=False, default=str)


__all__ = ["GatewayChatModel"]
