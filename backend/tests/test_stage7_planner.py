from __future__ import annotations

import pytest

from app.reporting.planner import (
    ReportPlanner,
    ReportSectionPlan,
    SectionDependencyGraph,
)
from app.reporting.registry import (
    build_default_report_type_registry,
    build_default_template_definition_registry,
)


def test_section_dag_orders_dependencies_and_finds_dependents() -> None:
    graph = SectionDependencyGraph()
    graph.add("overview")
    graph.add("analysis", ["overview"])
    graph.add("conclusion", ["analysis"])
    assert graph.topological_order() == ["overview", "analysis", "conclusion"]
    assert graph.dependents_of("overview") == {"analysis", "conclusion"}


def test_section_dag_rejects_cycle() -> None:
    graph = SectionDependencyGraph()
    graph._dependencies = {"a": {"b"}, "b": {"a"}}
    with pytest.raises(ValueError, match="cycle"):
        graph.topological_order()


def test_planner_only_creates_requirements_and_missing_source_records() -> None:
    planner = ReportPlanner()
    report_type = build_default_report_type_registry().get("slope_stability")
    template = build_default_template_definition_registry().get("system_slope_stability", 1)
    plan = planner.plan(
        user_request="根据当前项目资料生成边坡稳定性分析报告",
        report_type=report_type,
        template=template,
        project_name="测试项目",
        available_source_categories={"project_metadata"},
        available_artifacts=set(),
        available_tables=set(),
    )
    assert plan.title.endswith("测试项目")
    assert plan.required_queries
    assert plan.required_evidence
    assert any(
        item.requirement_type == "missing_workflow_artifact"
        for item in plan.missing_requirements
    )
    assert any(item.requirement_type == "missing_figure" for item in plan.missing_requirements)


def test_report_section_plan_is_structured() -> None:
    item = ReportSectionPlan(
        section_key="overview",
        title="项目概况",
        level=1,
        order_index=1,
        generation_mode="hybrid",
    )
    assert item.depends_on == []
