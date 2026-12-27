import pytest

from app.agent.router.intent_router import IntentRouter
from app.agent.router.route_rules import fallback_route
from app.agent.router.route_schema import RouteResult


def test_rule_fallback_detects_complex_mixed_task() -> None:
    result = fallback_route("查询胶东金矿床，做5km缓冲，并结合知识库分析控矿规律")
    assert result.intent == "mixed"
    assert result.is_complex is True
    assert result.requires_planning is True


@pytest.mark.asyncio
async def test_auto_router_uses_mock_structured_output() -> None:
    result = await IntentRouter().route("查询胶东地区成矿概率大于0.6的区域")
    assert result.intent == "data_query"
    assert result.reason_summary


@pytest.mark.asyncio
async def test_manual_router_has_priority() -> None:
    result = await IntentRouter().route("根据知识库回答", mode="query")
    assert result.intent == "data_query"
    assert result.confidence == 1.0


@pytest.mark.asyncio
async def test_auto_router_rule_guard_rejects_conflicting_llm_route() -> None:
    class ConflictingGateway:
        async def structured(self, _request, _response_model):
            return RouteResult(
                intent="knowledge_rag",
                confidence=0.99,
                is_complex=False,
                requires_planning=False,
                candidate_capabilities=["knowledge_rag"],
                reason_summary="模型给出的冲突路由",
            )

    result = await IntentRouter(gateway=ConflictingGateway()).route("查询当前项目的钻孔数据")

    assert result.intent == "data_query"
    assert result.is_complex is False
    assert result.requires_planning is False


@pytest.mark.asyncio
async def test_auto_router_rule_guard_rejects_capability_escalation() -> None:
    class EscalatingGateway:
        async def structured(self, _request, _response_model):
            return RouteResult(
                intent="data_query",
                confidence=0.99,
                is_complex=False,
                requires_planning=False,
                candidate_capabilities=["data_query", "workflow"],
                reason_summary="模型尝试额外声明工作流能力",
            )

    result = await IntentRouter(gateway=EscalatingGateway()).route("查询当前项目的钻孔数据")

    assert result.intent == "data_query"
    assert result.candidate_capabilities == ["data_query"]
