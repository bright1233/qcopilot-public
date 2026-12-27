import pytest

from app.agent.planner.plan_validator import PlanValidator
from app.agent.planner.task_planner import TaskPlanner, build_mock_complex_plan
from app.agent.router.route_rules import fallback_route
from app.tools.registry import build_default_registry


@pytest.mark.asyncio
async def test_complex_task_produces_structured_dag() -> None:
    message = "查询胶东金矿床，做5km缓冲，并结合知识库分析控矿规律"
    route = fallback_route(message)
    plan = await TaskPlanner().plan(message, route)
    assert plan.steps
    assert plan.requires_confirmation is True
    validation = PlanValidator(build_default_registry()).validate(plan)
    assert validation.valid is True, validation.errors
    assert len(validation.ordered_step_ids) == len(plan.steps)


@pytest.mark.asyncio
async def test_simple_task_uses_direct_plan() -> None:
    route = fallback_route("查询当前项目所有钻孔数据")
    plan = await TaskPlanner().plan("查询当前项目所有钻孔数据", route)
    assert plan.metadata["direct"] is True
    assert plan.steps[0].tool_name == "data.query"


def test_validator_rejects_unknown_tool_and_cycle() -> None:
    from app.agent.planner.plan_schema import PlanStep, TaskPlan

    plan = TaskPlan(
        plan_id="plan_bad",
        goal="bad",
        summary="bad",
        estimated_complexity="high",
        steps=[
            PlanStep(
                id="a",
                order=1,
                action="bad",
                capability="bad",
                tool_name="not.registered",
                description="bad",
                depends_on=["b"],
            ),
            PlanStep(
                id="b",
                order=2,
                action="bad",
                capability="bad",
                tool_name="not.registered",
                description="bad",
                depends_on=["a"],
            ),
        ],
    )
    result = PlanValidator(build_default_registry()).validate(plan)
    assert result.valid is False
    assert any("未注册" in error for error in result.errors)
    assert any("环" in error for error in result.errors)


def test_production_runtime_rejects_mock_complex_plan(monkeypatch) -> None:
    monkeypatch.setattr("app.agent.planner.task_planner.settings.runtime_profile", "production")

    with pytest.raises(RuntimeError, match="cannot build mock plans"):
        build_mock_complex_plan("执行空间分析", fallback_route("执行空间分析"))
