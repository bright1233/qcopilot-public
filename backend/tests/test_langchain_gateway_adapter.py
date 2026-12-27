from __future__ import annotations

import asyncio
import json

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent.langchain_model import GatewayChatModel
from app.llm.models import LLMResponse, LLMToolCall, LLMUsage


class FakeGateway:
    def __init__(self) -> None:
        self.requests = []

    async def chat(self, request):
        self.requests.append(request)
        return LLMResponse(
            provider="fake",
            model="fake-model",
            content="",
            tool_calls=[
                LLMToolCall(
                    id="call-1",
                    name="rag.search",
                    arguments={"query": "区域成矿规律"},
                )
            ],
            usage=LLMUsage(input_tokens=11, output_tokens=3, total_tokens=14),
        )


def test_gateway_chat_model_returns_langchain_tool_calls_and_usage() -> None:
    gateway = FakeGateway()
    usages = []
    model = GatewayChatModel(
        gateway,
        role="tool_reasoner",
        usage_recorder=lambda **usage: usages.append(usage),
    ).bind_tools(
        [
            {
                "type": "function",
                "function": {
                    "name": "rag.search",
                    "description": "搜索知识库",
                    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}},
                },
            }
        ]
    )

    response = asyncio.run(model.ainvoke([HumanMessage(content="查区域成矿规律")]))

    assert response.tool_calls == [
        {
            "name": "rag.search",
            "args": {"query": "区域成矿规律"},
            "id": "call-1",
            "type": "tool_call",
        }
    ]
    assert usages == [{"input_tokens": 11, "output_tokens": 3}]
    assert gateway.requests[0].tools[0]["function"]["name"] == "rag.search"


def test_any_tool_choice_normalizes_for_openai_compatible_providers() -> None:
    gateway = FakeGateway()
    model = GatewayChatModel(gateway, role="tool_reasoner").bind_tools(
        [
            {
                "type": "function",
                "function": {
                    "name": "ReportContentIR",
                    "description": "Return a structured report section.",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
        tool_choice="any",
    )

    asyncio.run(model.ainvoke([HumanMessage(content="生成结构化内容")]))

    assert gateway.requests[0].tool_choice == {
        "type": "function",
        "function": {"name": "ReportContentIR"},
    }


def test_gateway_chat_model_preserves_tool_call_history_for_next_turn() -> None:
    gateway = FakeGateway()
    model = GatewayChatModel(gateway, role="tool_reasoner")
    assistant = AIMessage(
        content="",
        tool_calls=[
            {
                "id": "call-9",
                "name": "rag.search",
                "args": {"query": "矿床"},
                "type": "tool_call",
            }
        ],
    )
    asyncio.run(
        model.ainvoke(
            [
                HumanMessage(content="检索矿床"),
                assistant,
                ToolMessage(
                    content=json.dumps({"citations": ["citation-1"]}),
                    tool_call_id="call-9",
                    name="rag.search",
                ),
            ]
        )
    )

    messages = gateway.requests[0].messages
    assert messages[1].tool_calls[0]["id"] == "call-9"
    assert json.loads(messages[1].tool_calls[0]["function"]["arguments"]) == {"query": "矿床"}
    assert messages[2].role == "tool"
    assert messages[2].tool_call_id == "call-9"
