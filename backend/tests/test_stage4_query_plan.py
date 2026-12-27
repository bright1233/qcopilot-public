import pytest

from app.data_query.engine import DataQueryEngine, DataQueryRequest
from app.data_query.executor import QueryCost, RawQueryExecution
from app.data_query.guard import GuardReport, PermissionContext, SQLGuard, SQLGuardError
from app.data_query.intent import QueryIntentParser
from app.data_query.plan import DataQueryPlan
from app.data_query.planner import DataQueryPlanner
from app.data_query.region_catalog import SpatialRegionMatch, spatial_region_catalog
from app.data_query.resolver import (
    DataSourceResolver,
    ResolvedColumn,
    ResolvedDataContext,
    ResolvedTable,
)
from app.data_query.sql import DeterministicSQLBuilder, SQLCandidate


def _permission(*tables: str) -> PermissionContext:
    return PermissionContext(
        project_id="project_001",
        allowed_data_sources=["stage4-postgis-local"],
        allowed_tables=[f"qcopilot_stage4.{table}" for table in tables],
        allowed_columns={
            f"qcopilot_stage4.{table}": [
                "id",
                "name",
                "project_id",
                "mineral_type",
                "au_ppb",
                "geom",
            ]
            for table in tables
        },
    )


def test_deterministic_builder_and_guard_cover_attribute_aggregate_and_spatial() -> None:
    parser = QueryIntentParser()
    resolver = DataSourceResolver()
    planner = DataQueryPlanner()
    builder = DeterministicSQLBuilder()
    guard = SQLGuard()

    cases = [
        ("查询Au大于100ppb的化探点", None, ("geochem_samples",)),
        (
            "统计不同矿种的矿床数量",
            None,
            ("deposits",),
        ),
        (
            "当前地图范围内的所有金矿床",
            {"xmin": 119.9, "ymin": 36.9, "xmax": 120.2, "ymax": 37.2},
            ("deposits",),
        ),
        ("查询金矿床附近2公里内的断层", None, ("deposits", "faults")),
    ]
    for question, extent, tables in cases:
        intent = parser.parse(question, project_id="project_001")
        context = resolver.resolve(intent, current_map_extent=extent)
        plan = planner.plan(intent, context)
        candidate = builder.build(plan, context)
        report = guard.validate(
            candidate,
            permission=_permission(*tables),
            data_source_id="stage4-postgis-local",
        )
        assert report.statement_type == "SELECT"
        assert report.limit == 200


def test_governed_region_hint_builds_parameterized_spatial_predicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    region = SpatialRegionMatch(
        region_id="region_zhaoyuan",
        name="招远市",
        name_short="招远",
        region_type="administrative",
        region_type_name="行政区",
        source_table="qcopilot_stage4.admin_regions",
        source_id="admin_001",
        region_code="370685",
        geometry="POLYGON((119.95 36.95,120.12 36.95,120.12 37.12,119.95 37.12,119.95 36.95))",
        metadata={"project_id": "project_001", "srid": 4490},
        aliases=("招远",),
        confidence=0.98,
    )
    monkeypatch.setattr(spatial_region_catalog, "match_in_text", lambda *args, **kwargs: [region])
    intent = QueryIntentParser().parse("查询招远市的矿床", project_id="project_001")
    assert intent.region_hints == ["招远市"]
    assert intent.spatial_relation is not None
    assert intent.spatial_relation.relation == "within"

    context = ResolvedDataContext(
        data_source_id="stage4-postgis-local",
        tables=[
            ResolvedTable(
                schema_name="qcopilot_stage4",
                table="deposits",
                columns=[
                    ResolvedColumn(
                        table="deposits",
                        column="name",
                        data_type="text",
                        queryable=True,
                        sensitive=False,
                    ),
                    ResolvedColumn(
                        table="deposits",
                        column="id",
                        data_type="text",
                        queryable=True,
                        sensitive=False,
                    ),
                    ResolvedColumn(
                        table="deposits",
                        column="project_id",
                        data_type="text",
                        queryable=True,
                        sensitive=False,
                    ),
                    ResolvedColumn(
                        table="deposits",
                        column="geom",
                        data_type="geometry",
                        queryable=True,
                        sensitive=False,
                        geometry_type="POINT",
                        srid=4490,
                    ),
                ],
            )
        ],
        geometry_context={"region_filter": intent.region_candidates[0]},
    )
    plan = DataQueryPlanner().plan(intent, context)
    candidate = DeterministicSQLBuilder().build(plan, context)
    assert "ST_Within" in candidate.sql
    assert candidate.params["p_region_wkt"].startswith("POLYGON")
    report = SQLGuard().validate(
        candidate,
        permission=_permission("deposits"),
        data_source_id="stage4-postgis-local",
    )
    assert "st_geomfromtext" in report.referenced_functions

    aggregate_intent = QueryIntentParser().parse("统计招远市的矿床数量", project_id="project_001")
    aggregate_context = context.model_copy(
        update={"geometry_context": {"region_filter": aggregate_intent.region_candidates[0]}}
    )
    aggregate_plan = DataQueryPlanner().plan(aggregate_intent, aggregate_context)
    assert aggregate_plan.projections[0].aggregate == "count"
    assert aggregate_plan.expected_geometry is False


def test_query_plan_override_is_revalidated_and_rehashed() -> None:
    engine = DataQueryEngine()
    request = DataQueryRequest(
        message="查询招远市的矿床",
        project_id="project_001",
        task_id="task_plan_edit",
    )
    prepared = engine.prepare(request)
    assert prepared["status"] == "ready"

    edited_plan = DataQueryPlan.model_validate(prepared["plan"]).model_copy(update={"limit": 1})
    edited = engine.prepare(request.model_copy(update={"plan_override": edited_plan}))
    assert edited["status"] == "ready"
    assert edited["plan"]["limit"] == 1
    assert edited["plan_hash"] != prepared["plan_hash"]

    unsafe = edited_plan.model_copy(update={"base_table": "pg_shadow_tables"})
    rejected = engine.prepare(request.model_copy(update={"plan_override": unsafe}))
    assert rejected["status"] == "waiting_user"
    assert rejected["plan_errors"]


def test_query_plan_override_is_used_for_final_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = DataQueryEngine()
    request = DataQueryRequest(
        message="查询招远市的矿床",
        project_id="project_001",
        task_id="task_plan_edit_execute",
    )
    prepared = engine.prepare(request)
    edited_plan = DataQueryPlan.model_validate(prepared["plan"]).model_copy(update={"limit": 1})
    edited_request = request.model_copy(update={"plan_override": edited_plan})
    edited_prepared = engine.prepare(edited_request)
    captured: dict[str, object] = {}

    def fake_execute(candidate, *, permission, data_source_id):
        captured["sql"] = candidate.sql
        captured["params"] = candidate.params
        return RawQueryExecution(
            columns=["id"],
            rows=[{"id": "deposit-1"}],
            row_count=1,
            truncated=False,
            execution_ms=1,
            cost=QueryCost(total_cost=1, estimated_rows=1),
            guard=GuardReport(statement_type="SELECT", limit=1),
        )

    monkeypatch.setattr(engine.executor, "execute", fake_execute)
    monkeypatch.setattr(engine.store, "save", lambda *args, **kwargs: args[0])
    result = engine.run(
        edited_request.model_copy(update={"confirmed_plan_hash": edited_prepared["plan_hash"]})
    )

    assert result["status"] == "completed"
    assert "LIMIT :p_limit" in str(captured["sql"])
    assert captured["params"]["p_limit"] == 1
    assert result["query_plan"]["limit"] == 1


@pytest.mark.parametrize(
    ("sql", "params", "message"),
    [
        ("DROP TABLE qcopilot_stage4.deposits", {}, "SELECT"),
        ("SELECT 1; DROP TABLE qcopilot_stage4.deposits", {}, "multi-statement"),
        ("SELECT * FROM pg_catalog.pg_tables LIMIT 1", {}, "system catalog"),
        ("SELECT pg_sleep(1) FROM qcopilot_stage4.deposits LIMIT 1", {}, "function"),
        ("SELECT id FROM qcopilot_stage4.deposits LIMIT 3000", {}, "LIMIT"),
        ("SELECT id FROM qcopilot_stage4.deposits FOR UPDATE LIMIT 1", {}, "locking"),
        ("SELECT id FROM qcopilot_stage4.deposits", {}, "LIMIT"),
        ("SELECT secret FROM qcopilot_stage4.deposits LIMIT 1", {}, "column"),
        (
            "WITH deleted AS (DELETE FROM qcopilot_stage4.deposits "
            "WHERE project_id = 'project_001' RETURNING id) "
            "SELECT id FROM deleted LIMIT 1",
            {},
            "data-modifying",
        ),
        (
            "WITH updated AS (UPDATE qcopilot_stage4.deposits SET name = 'x' "
            "WHERE project_id = 'project_001' RETURNING id) "
            "SELECT id FROM updated LIMIT 1",
            {},
            "data-modifying",
        ),
        (
            "WITH inserted AS (INSERT INTO qcopilot_stage4.deposits "
            "(id, project_id) VALUES (1, 'project_001') RETURNING id) "
            "SELECT id FROM inserted LIMIT 1",
            {},
            "data-modifying",
        ),
    ],
)
def test_sql_guard_rejects_unsafe_candidates(
    sql: str,
    params: dict[str, object],
    message: str,
) -> None:
    candidate = SQLCandidate(sql=sql, params=params)
    with pytest.raises(SQLGuardError, match=message):
        SQLGuard().validate(
            candidate,
            permission=_permission("deposits"),
            data_source_id="stage4-postgis-local",
        )
