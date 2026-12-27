import json
from typing import Any, Literal

from pydantic import BaseModel, Field

LLMRole = Literal[
    "router",
    "planner",
    "chat",
    "synthesizer",
    "tool_reasoner",
    "report_planner",
    "report_section_writer",
    "report_validator",
    "report_repair",
    "report_summarizer",
]
LLMMessageRole = Literal["system", "user", "assistant", "tool"]


class LLMMessage(BaseModel):
    role: LLMMessageRole
    content: str | None = None
    name: str | None = None
    tool_call_id: str | None = None
    tool_calls: list[dict[str, Any]] | None = None


class LLMToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class LLMUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cached_tokens: int | None = None


class LLMRequest(BaseModel):
    role: LLMRole
    messages: list[LLMMessage]
    provider: str | None = None
    model: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    stream: bool = False
    tools: list[dict[str, Any]] | None = None
    tool_choice: str | dict[str, Any] | None = None
    structured_output: dict[str, Any] | None = None
    project_id: str | None = None
    conversation_id: str | None = None
    task_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class LLMResponse(BaseModel):
    provider: str
    model: str
    content: str | None = None
    tool_calls: list[LLMToolCall] = Field(default_factory=list)
    finish_reason: str | None = None
    usage: LLMUsage | None = None
    latency_ms: int = 0
    raw_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class LLMStreamChunk(BaseModel):
    provider: str
    model: str
    content: str | None = None
    tool_calls: list[LLMToolCall] = Field(default_factory=list)
    finish_reason: str | None = None
    usage: LLMUsage | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


def compact_messages(messages: list[LLMMessage]) -> list[dict[str, Any]]:
    """Convert provider-neutral messages to the compatible chat shape."""

    return [message.model_dump(exclude_none=True) for message in messages]


def structured_json_schema(schema: dict[str, Any] | None) -> dict[str, Any] | None:
    if not schema:
        return None
    return schema


def json_content(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
