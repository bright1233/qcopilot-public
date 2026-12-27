from app.agent.router.route_policy import SupervisorRouter
from app.agent.router.route_schema import RouteResult


def _route(**kwargs):
    payload = {
        "intent": "workflow",
        "confidence": 0.9,
        "is_complex": True,
        "requires_planning": True,
        "candidate_capabilities": ["workflow"],
        "reason_summary": "workflow",
    }
    payload.update(kwargs)
    return RouteResult(**payload)


def test_supervisor_routes_gis_to_plan_and_execute():
    decision = SupervisorRouter.decide(_route(), effective_mode="auto")
    assert decision.domain == "gis_workflow"
    assert decision.execution_mode == "plan_and_execute"
    assert "domain_orchestrator" in decision.reason_codes


def test_supervisor_routes_mixed_to_mission_worker():
    decision = SupervisorRouter.decide(
        _route(intent="mixed", candidate_capabilities=["data_query", "workflow"]),
        effective_mode="auto",
    )
    assert decision.domain == "mission_async"
    assert decision.execution_mode == "async_worker"


def test_supervisor_uses_mission_resolver_for_multiple_capabilities_without_mixed_intent():
    decision = SupervisorRouter.decide(
        _route(intent="workflow", candidate_capabilities=["data_query", "workflow"]),
        effective_mode="auto",
    )
    assert decision.execution_mode == "async_worker"
    assert decision.reason_codes == ["mission_resolver", "mission_supervisor"]


def test_supervisor_uses_mission_resolver_for_cross_domain_message():
    decision = SupervisorRouter.decide(
        _route(intent="workflow", candidate_capabilities=["workflow"]),
        effective_mode="auto",
        message="先查询矿床，再做缓冲并生成报告",
    )
    assert decision.execution_mode == "async_worker"
    assert decision.mission_required is True
    assert decision.domain_run_type == "mission"
    assert decision.policy_version == SupervisorRouter.VERSION
    assert "mission_resolver" in decision.reason_codes


def test_explicit_mode_overrides_model_intent():
    decision = SupervisorRouter.decide(_route(intent="general_chat"), effective_mode="query")
    assert decision.domain == "data_query"
    assert decision.execution_mode == "agent_team"
    assert "explicit_mode" in decision.reason_codes


def test_explicit_chat_mode_stops_gis_request_with_mode_guidance():
    decision = SupervisorRouter.decide(
        _route(intent="general_chat", is_complex=False, requires_planning=False, candidate_capabilities=["general_chat"]),
        effective_mode="chat",
        message="对道路建立1公里缓冲并扣除保护区",
    )
    assert decision.execution_mode == "clarification"
    assert decision.needs_user_clarification is True
    assert "explicit_mode_conflict" in decision.reason_codes
    assert "工作流规划" in (decision.clarification_question or "")


def test_low_confidence_requires_clarification():
    decision = SupervisorRouter.decide(_route(confidence=0.2), effective_mode="auto")
    assert decision.domain == "clarification"
    assert decision.needs_user_clarification is True
