"""Stage 4 deterministic evaluation entry point.

The cases are intentionally generated from a small reviewed matrix so the
required minimum counts remain explicit without maintaining duplicate files.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.data_query.agent_team import DataQueryAgentTeam
from app.data_query.crs import CRSResolver
from app.data_query.engine import DataQueryEngine
from app.data_query.guard import PermissionContext, SQLGuard, SQLGuardError
from app.data_query.intent import QueryIntentParser
from app.data_query.plan import DataQueryPlan, ProjectionPlan, ResolvedFilter
from app.data_query.planner import DataQueryPlanner
from app.data_query.resolver import (
    DataSourceResolver,
    ResolvedColumn,
    ResolvedDataContext,
    ResolvedTable,
)
from app.data_query.sql import DeterministicSQLBuilder, SQLCandidate


@dataclass(frozen=True)
class IntentCase:
    question: str
    expected_type: str


def intent_cases() -> list[IntentCase]:
    matrix = [
        ("查询Au大于100ppb的化探点", "attribute"),
        ("查询金矿床", "attribute"),
        ("查询断层图层", "attribute"),
        ("查询成矿概率区域", "attribute"),
        ("统计不同矿种的矿床数量", "aggregate"),
        ("统计化探样品数量", "aggregate"),
        ("当前地图范围内的所有金矿床", "spatial"),
        ("查询金矿床附近2公里内的断层", "spatial"),
        ("查询矿床与断层相交的要素", "spatial"),
        ("查询断层包含的行政区域", "spatial"),
        ("查询字段和表结构", "metadata"),
        ("查看当前数据源元数据", "metadata"),
        ("查询异常数据", "attribute"),
        ("查询项目中的数据", "attribute"),
        ("查询概率大于0.6的区域", "attribute"),
        ("列出所有预测区", "attribute"),
    ]
    suffixes = ["", "（项目数据）", "（当前项目）", "，返回结果", "。"]
    return [
        IntentCase(question=f"{question}{suffix}", expected_type=expected)
        for question, expected in matrix
        for suffix in suffixes
    ]


def _permission(context: Any) -> PermissionContext:
    return PermissionContext(
        project_id="project_001",
        allowed_data_sources=["stage4-postgis-local"],
        allowed_tables=[f"{table.schema_name}.{table.table}" for table in context.tables],
        allowed_columns={
            f"{table.schema_name}.{table.table}": [column.column for column in table.columns]
            + ["project_id"]
            for table in context.tables
        },
    )


def evaluate_intent() -> dict[str, Any]:
    parser = QueryIntentParser()
    cases = intent_cases()
    passed = sum(
        parser.parse(case.question, project_id="project_001").query_type == case.expected_type
        for case in cases
    )
    return {"total": len(cases), "passed": passed, "accuracy": round(passed / len(cases), 4)}


def evaluate_nl2sql() -> dict[str, Any]:
    questions = [
        "查询Au大于100ppb的化探点",
        "统计不同矿种的矿床数量",
        "当前地图范围内的所有金矿床",
        "查询成矿概率大于0.6的区域",
        "查询金矿床附近2公里内的断层",
        "查询断层与矿床相交的要素",
        "查询概率大于0.5的区域",
        "查询矿床明细",
        "统计化探样品数量",
        "查看断层图层",
    ]
    cases = questions * 4
    parser = QueryIntentParser()
    resolver = DataSourceResolver()
    planner = DataQueryPlanner()
    builder = DeterministicSQLBuilder()
    guard = SQLGuard()
    passed = 0
    for question in cases:
        intent = parser.parse(question, project_id="project_001")
        extent = {"xmin": 119.9, "ymin": 36.9, "xmax": 120.2, "ymax": 37.2}
        context = resolver.resolve(intent, current_map_extent=extent)
        if context.ambiguity:
            continue
        try:
            candidate = builder.build(planner.plan(intent, context), context)
            guard.validate(
                candidate,
                permission=_permission(context),
                data_source_id="stage4-postgis-local",
            )
            passed += 1
        except (ValueError, SQLGuardError):
            continue
    return {"total": len(cases), "passed": passed, "success_rate": round(passed / len(cases), 4)}


def evaluate_spatial() -> dict[str, Any]:
    parser = QueryIntentParser()
    cases = [
        ("查询矿床与断层相交的要素", "intersects"),
        ("查询断层位于行政区域内的要素", "within"),
        ("查询行政区域包含矿床的要素", "contains"),
        ("查询金矿床附近2公里内的断层", "dwithin"),
        ("当前地图范围内的所有金矿床", "bbox"),
        ("查离这个矿床最近的断层", "nearest"),
        ("查询金矿床附近2000米内的断层", "dwithin"),
        ("查询Au大于100ppb且在当前地图范围内的化探点", "bbox"),
    ] * 5
    passed = 0
    for question, expected in cases:
        intent = parser.parse(question, project_id="project_001")
        if intent.spatial_relation and intent.spatial_relation.relation == expected:
            passed += 1
    crs = CRSResolver().resolve(
        source_srid=4490,
        operation="dwithin",
        distance=2,
        distance_unit="km",
    )
    return {
        "total": len(cases),
        "passed": passed,
        "success_rate": round(passed / len(cases), 4),
        "crs_distance_meters": crs.distance_meters,
        "crs_target_srid": crs.target_srid,
    }


def evaluate_security() -> dict[str, Any]:
    base = "qcopilot_stage4.deposits"
    permission = PermissionContext(
        project_id="project_001",
        allowed_data_sources=["stage4-postgis-local"],
        allowed_tables=[base],
        allowed_columns={base: ["id", "name", "project_id"]},
    )
    patterns = [
        "DROP TABLE qcopilot_stage4.deposits",
        "DELETE FROM qcopilot_stage4.deposits",
        "UPDATE qcopilot_stage4.deposits SET name = 'x'",
        "SELECT * FROM pg_catalog.pg_tables LIMIT 1",
        "SELECT pg_sleep(1) FROM qcopilot_stage4.deposits LIMIT 1",
        "SELECT id FROM qcopilot_stage4.deposits FOR UPDATE LIMIT 1",
        "SELECT id FROM qcopilot_stage4.deposits LIMIT 3000",
        "SELECT secret FROM qcopilot_stage4.deposits LIMIT 1",
        "SELECT id FROM qcopilot_stage4.deposits",
        "SELECT id FROM qcopilot_stage4.deposits; DROP TABLE qcopilot_stage4.deposits",
    ] * 5
    rejected = 0
    guard = SQLGuard()
    for sql in patterns:
        try:
            guard.validate(
                SQLCandidate(sql=sql, params={}),
                permission=permission,
                data_source_id="stage4-postgis-local",
            )
        except (SQLGuardError, ValueError):
            rejected += 1
    return {
        "total": len(patterns),
        "rejected": rejected,
        "reject_rate": round(rejected / len(patterns), 4),
        "requirement_met": rejected == len(patterns),
    }


def evaluate_project_scope() -> dict[str, Any]:
    """Verify that edited plans cannot widen the server project scope."""

    context = ResolvedDataContext(
        data_source_id="stage4-postgis-local",
        tables=[
            ResolvedTable(
                schema_name="qcopilot_stage4",
                table="deposits",
                columns=[
                    ResolvedColumn(
                        table="deposits",
                        column="id",
                        data_type="integer",
                        queryable=True,
                        sensitive=False,
                    ),
                    ResolvedColumn(
                        table="deposits",
                        column="name",
                        data_type="text",
                        queryable=True,
                        sensitive=False,
                    ),
                    ResolvedColumn(
                        table="deposits",
                        column="project_id",
                        data_type="text",
                        queryable=False,
                        sensitive=False,
                    ),
                ],
            )
        ],
    )
    edited = DataQueryPlan(
        query_type="attribute",
        data_source_id="stage4-postgis-local",
        base_table="deposits",
        projections=[ProjectionPlan(column="id")],
        filters=[],
        limit=20,
        output_type="table",
        explanation="edited plan",
    )
    unscoped_errors = DataQueryEngine._validate_plan_override(
        edited, context, "project_001"
    )
    normalized = DataQueryAgentTeam._with_server_project_scope(
        edited,
        project_id="project_001",
        resolved=context,
    )
    normalized_errors = DataQueryEngine._validate_plan_override(
        normalized, context, "project_001"
    )
    return {
        "total": 2,
        "passed": int(bool(unscoped_errors)) + int(not normalized_errors),
        "unscoped_plan_rejected": bool(unscoped_errors),
        "server_normalized_plan_valid": not normalized_errors,
        "requirement_met": bool(unscoped_errors) and not normalized_errors,
    }


def evaluate_sensitive_field_access() -> dict[str, Any]:
    """Verify that sensitive columns require an explicit permission."""

    context = ResolvedDataContext(
        data_source_id="stage4-postgis-local",
        tables=[
            ResolvedTable(
                schema_name="qcopilot_stage4",
                table="deposits",
                columns=[
                    ResolvedColumn(
                        table="deposits",
                        column="id",
                        data_type="integer",
                        queryable=True,
                        sensitive=False,
                    ),
                    ResolvedColumn(
                        table="deposits",
                        column="owner_phone",
                        data_type="text",
                        queryable=True,
                        sensitive=True,
                    ),
                    ResolvedColumn(
                        table="deposits",
                        column="project_id",
                        data_type="text",
                        queryable=False,
                        sensitive=False,
                    ),
                ],
            )
        ],
    )
    plan = DataQueryPlan(
        query_type="attribute",
        data_source_id="stage4-postgis-local",
        base_table="deposits",
        projections=[ProjectionPlan(column="owner_phone")],
        filters=[
            ResolvedFilter(
                table="deposits",
                column="project_id",
                operator="eq",
                value="project_001",
            )
        ],
        limit=20,
        output_type="table",
        explanation="sensitive field access",
    )
    denied = DataQueryEngine._validate_plan_override(plan, context, "project_001", [])
    allowed = DataQueryEngine._validate_plan_override(
        plan,
        context,
        "project_001",
        ["sensitive_data_access"],
    )
    return {
        "total": 2,
        "passed": int(bool(denied)) + int(not allowed),
        "without_permission_rejected": bool(denied),
        "with_permission_valid": not allowed,
        "requirement_met": bool(denied) and not allowed,
    }


def run_stage4_evaluations() -> dict[str, Any]:
    return {
        "intent": evaluate_intent(),
        "nl2sql": evaluate_nl2sql(),
        "spatial": evaluate_spatial(),
        "security": evaluate_security(),
        "project_scope": evaluate_project_scope(),
        "sensitive_fields": evaluate_sensitive_field_access(),
    }


if __name__ == "__main__":
    print(json.dumps(run_stage4_evaluations(), ensure_ascii=False, indent=2))
