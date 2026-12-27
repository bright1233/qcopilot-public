from __future__ import annotations

import pytest

from app.core.config import settings
from app.tools.executor import ToolExecutor
from app.tools.registry import build_default_registry
from app.tools.schemas import ToolContext


@pytest.mark.asyncio
async def test_real_report_search_template_tool_uses_published_template() -> None:
    executor = ToolExecutor(build_default_registry())
    context = ToolContext(
        task_id="task_report_search",
        project_id="project_001",
        permissions=["report.read"],
        metadata={"report_database_url": settings.stage4_database_url},
    )

    result = await executor.execute(
        "report.search_template",
        {"report_type": "project_summary"},
        context,
        mode="report",
    )

    assert result.success is True
    assert result.data["status"] == "resolved"
    assert result.data["selected"]["templateId"] == "system_project_summary"


def test_real_report_tools_are_registered_with_strict_inputs() -> None:
    registry = build_default_registry()

    assert {registry.get(name).definition.name for name in (
        "report.search_template",
        "report.plan",
        "report.generate",
        "report.resume",
        "report.export",
    )} == {
        "report.search_template",
        "report.plan",
        "report.generate",
        "report.resume",
        "report.export",
    }
    assert registry.get("report.export").input_model.model_json_schema()["properties"]["format"]


def test_report_intent_direct_plan_uses_real_plan_tool() -> None:
    from app.agent.planner.direct_planner import build_direct_plan
    from app.agent.router.route_schema import RouteResult

    plan = build_direct_plan(
        "生成项目报告",
        RouteResult(
            intent="report",
            confidence=1,
            is_complex=False,
            candidate_capabilities=["report"],
            requires_planning=False,
            reason_summary="stage7 test",
        ),
    )

    assert plan.steps[0].tool_name == "report.plan"
    assert "user_request" in plan.steps[0].inputs
