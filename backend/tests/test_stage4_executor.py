from app.core.config import settings
from app.data_query.executor import ReadOnlyQueryExecutor
from app.data_query.guard import PermissionContext
from app.data_query.intent import QueryIntentParser
from app.data_query.planner import DataQueryPlanner
from app.data_query.resolver import DataSourceResolver
from app.data_query.sql import DeterministicSQLBuilder, SQLCandidate


def _execute(question: str, extent: dict[str, float] | None = None):
    intent = QueryIntentParser().parse(question, project_id="project_001")
    context = DataSourceResolver().resolve(intent, current_map_extent=extent)
    plan = DataQueryPlanner().plan(intent, context)
    candidate = DeterministicSQLBuilder().build(plan, context)
    permission = PermissionContext(
        project_id="project_001",
        allowed_data_sources=["stage4-postgis-local"],
        allowed_tables=[f"qcopilot_stage4.{table.table}" for table in context.tables],
        allowed_columns={
            f"qcopilot_stage4.{table.table}": [column.column for column in table.columns]
            + ["project_id"]
            for table in context.tables
        },
    )
    return ReadOnlyQueryExecutor().execute(
        candidate,
        permission=permission,
        data_source_id="stage4-postgis-local",
    )


def test_read_only_executor_applies_project_scope_and_real_database_query() -> None:
    result = _execute("查询Au大于100ppb的化探点")
    assert result.columns == ["au_ppb"]
    assert [int(row["au_ppb"]) for row in result.rows] == [185, 246]
    assert result.cost.total_cost > 0
    assert result.guard.statement_type == "SELECT"


def test_read_only_executor_runs_aggregate_and_bbox_queries() -> None:
    aggregate = _execute("统计不同矿种的矿床数量")
    assert aggregate.columns == ["mineral_type", "count"]
    assert {(row["mineral_type"], int(row["count"])) for row in aggregate.rows} == {
        ("gold", 2),
        ("copper", 1),
    }

    bbox = _execute(
        "当前地图范围内的所有金矿床",
        {"xmin": 119.9, "ymin": 36.9, "xmax": 120.2, "ymax": 37.2},
    )
    assert bbox.row_count == 3
    assert "geom" in bbox.columns
    assert all(row["geom"] for row in bbox.rows)


def test_postgresql_rls_blocks_cross_project_rows_when_query_role_is_enabled() -> None:
    if not settings.stage4_query_role:
        return
    candidate = SQLCandidate(
        sql=(
            'SELECT base."id" FROM "qcopilot_stage4"."deposits" AS base '
            'WHERE base."project_id" = :p_other_project LIMIT :p_limit'
        ),
        params={"p_other_project": "project_002", "p_limit": 200},
    )
    permission = PermissionContext(
        project_id="project_001",
        allowed_data_sources=["stage4-postgis-local"],
        allowed_tables=["qcopilot_stage4.deposits"],
        allowed_columns={"qcopilot_stage4.deposits": ["id", "project_id"]},
    )
    result = ReadOnlyQueryExecutor().execute(
        candidate,
        permission=permission,
        data_source_id="stage4-postgis-local",
    )
    assert result.rows == []
