from __future__ import annotations

import pytest

from app.agent.executor.result_synthesizer import synthesize_result
from app.agent.planner.direct_planner import build_direct_plan
from app.agent.router.route_rules import fallback_route
from app.agent.router.route_schema import RouteResult
from app.llm.models import LLMResponse
from app.tools.executor import ToolExecutor
from app.tools.real.chat import _validate_answer
from app.tools.registry import build_default_registry
from app.tools.schemas import ToolContext


class RecordingGateway:
    def __init__(self) -> None:
        self.requests = []

    async def chat(self, request):
        self.requests.append(request)
        answer = (
            "你好，我是 QCopilot 地矿智能体助手。"
            if request.role == "chat"
            else "这是基于受控结果生成的回答。"
        )
        return LLMResponse(
            provider="qwen",
            model="qwen-plus",
            content=answer,
            metadata={"gateway": {"fallback_used": False}},
        )


@pytest.mark.asyncio
async def test_chat_and_final_answer_tools_call_real_gateway_roles() -> None:
    gateway = RecordingGateway()
    executor = ToolExecutor(build_default_registry(gateway))
    context = ToolContext(
        task_id="task_chat",
        project_id="project_001",
        conversation_id="conv_chat",
        permissions=["copilot.use"],
    )

    chat_result = await executor.execute(
        "chat.answer", {"message": "你好"}, context, mode="auto"
    )
    final_result = await executor.execute(
        "system.final_answer",
        {"message": "你好", "results": {"step_1": chat_result.model_dump()}},
        context,
        mode="auto",
    )

    assert chat_result.success is True
    assert chat_result.data["answer"].startswith("你好")
    assert final_result.success is True
    assert final_result.data["answer"] == "这是基于受控结果生成的回答。"
    assert [request.role for request in gateway.requests] == ["chat", "synthesizer"]
    assert all(request.metadata["allow_mock_fallback"] is False for request in gateway.requests)


def test_project_identity_answer_is_repaired_from_database_context() -> None:
    context = {
        "status": "resolved",
        "project_id": "project_hongya_geohazard",
        "project_name": "洪雅县地质灾害风险评估",
        "project_type": "地质灾害风险评估",
        "location": "四川省眉山市洪雅县",
        "layers": [{}] * 9,
        "data_assets": [{}] * 12,
    }
    answer = _validate_answer(
        "这是一个锂矿找矿项目。",
        message="请用一句话说明当前项目是什么",
        context_data=context,
    )
    assert "洪雅县地质灾害风险评估" in answer
    assert "锂矿" not in answer
    assert "source_ref=project_metadata:project_hongya_geohazard" in answer


def test_project_context_blocks_unsupported_topic() -> None:
    context = {
        "status": "resolved",
        "project_id": "project_hongya_geohazard",
        "project_name": "洪雅县地质灾害风险评估",
        "layers": [],
        "data_assets": [],
    }
    answer = _validate_answer(
        "可以开展稀有金属找矿突破。",
        message="这个项目能否开展稀有金属找矿突破？",
        context_data=context,
    )
    assert "资料未提供" in answer
    assert "稀有金属" in answer


def test_numeric_claim_without_source_is_rejected() -> None:
    context = {
        "status": "resolved",
        "project_id": "project_hongya_geohazard",
        "project_name": "洪雅县地质灾害风险评估",
    }
    answer = _validate_answer(
        "当前区域有 15 个高风险点。",
        message="当前区域有多少高风险点？",
        context_data=context,
    )
    assert "未绑定来源的数值" in answer


def test_numeric_claim_with_tool_source_is_preserved() -> None:
    context = {
        "status": "resolved",
        "project_id": "project_hongya_geohazard",
        "project_name": "洪雅县地质灾害风险评估",
    }
    answer = _validate_answer(
        "当前区域有 15 个高风险点。",
        message="当前区域有多少高风险点？",
        context_data=context,
        evidence={"source_refs": ["data.query:result_15"]},
    )
    assert answer == "当前区域有 15 个高风险点。"


def test_project_metadata_question_has_priority_over_quantity_keyword() -> None:
    result = fallback_route("请说明当前项目是什么，并列出已加载的图层数量和数据资产数量")

    assert result.intent == "general_chat"
    assert result.requires_planning is False


def test_project_context_does_not_override_explicit_data_report_or_mcp_actions() -> None:
    assert fallback_route("当前项目有哪些钻孔数据？").intent == "data_query"
    assert fallback_route("根据当前项目生成找矿预测报告。").intent == "report"
    assert fallback_route("通过QGIS获取当前项目图层。").intent == "mcp"


def test_project_identity_answer_always_uses_database_counts() -> None:
    context = {
        "status": "resolved",
        "project_id": "project_hongya_geohazard",
        "project_name": "洪雅县地质灾害风险评估",
        "project_type": "地质灾害风险评估",
        "location": "四川省眉山市洪雅县",
        "description": "四川省眉山市洪雅县隐患点风险评估与治理优先级闭环项目",
        "layers": [{}] * 9,
        "data_assets": [{}] * 12,
    }
    answer = _validate_answer(
        "当前项目是锂矿项目，已加载 99 个图层。",
        message="请说明当前项目是什么，并列出已加载的图层数量和数据资产数量",
        context_data=context,
    )

    assert "洪雅县地质灾害风险评估" in answer
    assert "9 个地图图层" in answer
    assert "12 个数据资产" in answer
    assert "锂矿" not in answer


def test_general_chat_direct_plan_does_not_add_second_synthesizer() -> None:
    plan = build_direct_plan(
        "你好",
        RouteResult(
            intent="general_chat",
            confidence=1,
            is_complex=False,
            candidate_capabilities=["general_chat"],
            requires_planning=False,
            reason_summary="test",
        ),
    )

    assert [step.tool_name for step in plan.steps] == ["chat.answer"]


def test_synthesizer_preserves_successful_chat_answer() -> None:
    answer = synthesize_result(
        "你好",
        [
            {
                "tool_name": "chat.answer",
                "success": True,
                "data": {"answer": "你好，我是 QCopilot。"},
            },
            {"tool_name": "system.final_answer", "success": False, "data": {}},
        ],
    )

    assert answer == "你好，我是 QCopilot。"
