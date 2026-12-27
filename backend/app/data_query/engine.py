from __future__ import annotations

from typing import Any

from pydantic import AliasChoices, BaseModel, Field

from app.core.config import Settings, get_settings
from app.data_query.agent_team import DataQueryAgentTeam
from app.data_query.catalog import schema_registry
from app.data_query.executor import ReadOnlyQueryExecutor
from app.data_query.guard import PermissionContext
from app.data_query.intent import QueryIntent, QueryIntentParser
from app.data_query.nl2sql import NL2SQLGenerator
from app.data_query.plan import DataQueryPlan
from app.data_query.planner import DataQueryPlanner
from app.data_query.resolver import DataSourceResolver, ResolvedDataContext
from app.data_query.results import QueryResultStore, ResultNormalizer
from app.data_query.strategy import (
    AgentStrategy,
    AttrStrategy,
    FileStrategy,
    QueryStrategy,
    QueryStrategyResolver,
)


class DataQueryRequest(BaseModel):
    message: str = Field(min_length=1)
    project_id: str | None = None
    user_id: str | None = None
    task_id: str
    data_source_id: str | None = None
    map_extent: dict[str, Any] | None = None
    selected_layers: list[str] = Field(default_factory=list)
    visible_layers: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    confirmed_plan_hash: str | None = None
    # A user-edited plan is still validated against the server-resolved
    # schema before SQL generation.  It never bypasses the read-only guard.
    plan_override: DataQueryPlan | None = None
    strategy: QueryStrategy | None = Field(
        default=None, validation_alias=AliasChoices("strategy", "query_strategy")
    )


class DataQueryEngine:
    """The real Stage 4 read-only data query chain."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.parser = QueryIntentParser()
        self.resolver = DataSourceResolver()
        self.planner = DataQueryPlanner(self.settings)
        self.generator = NL2SQLGenerator()
        self.executor = ReadOnlyQueryExecutor(settings=self.settings)
        self.agent_team = DataQueryAgentTeam(
            parser=self.parser,
            resolver=self.resolver,
            planner=self.planner,
            generator=self.generator,
            guard=self.executor.guard,
            validate_plan=self._validate_plan_override,
            permission_for=self._permission,
        )
        self.normalizer = ResultNormalizer()
        self.store = QueryResultStore(self.settings.stage4_database_url)
        self.strategy_resolver = QueryStrategyResolver()
        self.attr_strategy = AttrStrategy()
        self.agent_strategy = AgentStrategy()
        self.file_strategy = FileStrategy()

    def prepare(self, request: DataQueryRequest) -> dict[str, Any]:
        """Build an auditable query plan without touching user data.

        The UI uses this phase for preview/confirmation.  Execution remains a
        separate explicit operation so a model-generated plan cannot silently
        query a large layer.
        """

        decision = self.strategy_resolver.resolve(request.message, request.strategy)
        if decision.needs_user_clarification:
            return {
                "status": "waiting_user",
                "strategy": decision.strategy,
                "strategy_decision": decision.model_dump(mode="json"),
                "question": decision.question,
                "requires_confirmation": False,
            }
        if decision.strategy == "file":
            result = self.file_strategy.prepare(
                message=request.message,
                project_id=request.project_id,
                metadata=request.metadata,
            )
            result.setdefault("strategy_decision", decision.model_dump(mode="json"))
            return result
        if decision.strategy == "attr":
            prepared = self.attr_strategy.prepare(self.agent_team, request)
        else:
            prepared = self.agent_strategy.prepare(self.agent_team, request)
        prepared["strategy_decision"] = decision.model_dump(mode="json")
        return prepared

    @staticmethod
    def _validate_plan_override(
        plan: DataQueryPlan,
        resolved: Any,
        expected_project_id: str | None = None,
        permissions: list[str] | None = None,
    ) -> list[str]:
        """Keep edited plans inside the server-resolved read-only schema."""

        errors: list[str] = []
        sensitive_access = "sensitive_data_access" in set(permissions or []) or "*" in set(
            permissions or []
        )
        tables = {table.table: table for table in resolved.tables}
        if plan.data_source_id != resolved.data_source_id:
            errors.append("编辑后的计划不能切换当前已解析的数据源，请重新选择数据源后预览")
        if plan.base_table not in tables:
            errors.append(f"基表不在当前项目可查询 Schema 中：{plan.base_table}")
        if not expected_project_id:
            errors.append("查询缺少项目范围，不能执行")

        scoped_tables = {plan.base_table}
        if plan.spatial_plan and plan.spatial_plan.target_table:
            scoped_tables.add(plan.spatial_plan.target_table)
        if plan.spatial_plan and plan.spatial_plan.source_table:
            scoped_tables.add(plan.spatial_plan.source_table)
        scoped_tables.update(item.table for item in plan.joins)
        for table_name in sorted(scoped_tables):
            table = tables.get(table_name)
            if table is None:
                continue
            if not any(column.column == "project_id" for column in table.columns):
                errors.append(f"查询表缺少项目范围字段：{table_name}.project_id")
                continue
            project_filters = [
                item
                for item in plan.filters
                if item.table == table_name and item.column == "project_id"
            ]
            if len(project_filters) != 1:
                errors.append(f"查询必须包含唯一的项目范围条件：{table_name}.project_id")
                continue
            project_filter = project_filters[0]
            if project_filter.operator != "eq" or str(project_filter.value) != str(
                expected_project_id
            ):
                errors.append(f"项目范围条件不匹配：{table_name}.project_id")

        def ensure_column(table_name: str, column_name: str, label: str) -> None:
            table = tables.get(table_name)
            if table is None:
                errors.append(f"{label}引用了不可查询的表：{table_name}")
                return
            allowed = {
                item.column
                for item in table.columns
                if item.queryable and (not item.sensitive or sensitive_access)
            }
            if column_name not in allowed and column_name != "project_id":
                errors.append(f"{label}字段不可查询：{table_name}.{column_name}")

        for item in plan.joins:
            if item.table not in tables:
                errors.append(f"连接表不在当前项目可查询 Schema 中：{item.table}")
        for item in plan.projections:
            if item.column:
                ensure_column(plan.base_table, item.column, "输出")
        for item in plan.filters:
            ensure_column(item.table, item.column, "过滤条件")
        for item in plan.order_by:
            ensure_column(item.table, item.column, "排序条件")
        for item in plan.group_by:
            ensure_column(plan.base_table, item, "分组条件")
        spatial = plan.spatial_plan
        if spatial:
            if spatial.source_table not in tables:
                errors.append(f"空间源表不在当前项目可查询 Schema 中：{spatial.source_table}")
            else:
                ensure_column(spatial.source_table, spatial.source_geometry, "空间源几何")
            if spatial.target_table:
                if spatial.target_table not in tables:
                    errors.append(f"空间目标表不在当前项目可查询 Schema 中：{spatial.target_table}")
                elif spatial.target_geometry:
                    ensure_column(spatial.target_table, spatial.target_geometry, "空间目标几何")
            if spatial.distance_meters is not None and spatial.distance_meters < 0:
                errors.append("空间距离必须大于或等于 0")
        if plan.limit < 1 or plan.limit > 2000:
            errors.append("查询条数限制必须在 1 到 2000 之间")
        return list(dict.fromkeys(errors))

    def run(self, request: DataQueryRequest) -> dict[str, Any]:
        prepared = self.prepare(request)
        if prepared["status"] != "ready":
            return prepared
        if request.confirmed_plan_hash and request.confirmed_plan_hash != prepared["plan_hash"]:
            return {
                "status": "waiting_user",
                "question": "查询计划已发生变化，请重新预览并确认。",
                "requires_confirmation": True,
                "plan_hash": prepared["plan_hash"],
                "query_type": prepared.get("query_type"),
                "intent": prepared.get("intent"),
                "resolved": prepared.get("resolved"),
                "plan": prepared.get("plan"),
            }
        # Reuse the exact context that was previewed and confirmed.  Re-running
        # the parser/resolver/planner here could silently discard a user-edited
        # plan (for example a changed limit, filter, or spatial relation).
        intent = QueryIntent.model_validate(prepared["intent"])
        resolved = ResolvedDataContext.model_validate(prepared["resolved"])
        plan = DataQueryPlan.model_validate(prepared["plan"])
        candidate = self.generator.generate(plan, resolved)

        permission = self._permission(request, resolved)
        execution = self.executor.execute(
            candidate,
            permission=permission,
            data_source_id=resolved.data_source_id or "",
        )
        geometry_srid = self._geometry_srid(resolved)
        schema_version = schema_registry.grouped(resolved.data_source_id or "")["schema_version"]
        result = self.normalizer.normalize(
            execution,
            query_type=intent.query_type,
            srid=geometry_srid,
            feature_endpoint=(
                "/api/v1/query-results/{result_id}/features"
                if execution.columns and "geom" in execution.columns
                else None
            ),
        )
        if result.spatial:
            result.spatial.feature_endpoint = (
                f"/api/v1/query-results/{result.result_id}/features"
            )
        self.store.save(
            result,
            task_id=request.task_id,
            project_id=request.project_id or "",
            data_source_id=resolved.data_source_id or "",
            query_type=intent.query_type,
            query_plan=plan.model_dump(),
            schema_version=schema_version,
            safe_sql=candidate.sql,
        )
        data: dict[str, Any] = {
            "status": "completed",
            "strategy": prepared.get("strategy", request.strategy or "attr"),
            "strategy_decision": prepared.get("strategy_decision"),
            "query_message": request.message,
            "result_id": result.result_id,
            "query_type": result.query_type,
            "query_plan": plan.model_dump(mode="json"),
            "columns": [column.model_dump() for column in result.columns],
            "rows": result.rows[:20],
            "total_returned": result.total_returned,
            "truncated": result.truncated,
            "statistics": result.statistics,
            "spatial": result.spatial.model_dump() if result.spatial else None,
            "execution_ms": result.execution_ms,
            "warnings": result.warnings,
        }
        if result.spatial:
            data["layer"] = {
                "id": f"ai_layer_{result.result_id[-12:]}",
                "name": "智能问数结果",
                "type": "vector",
                "geometry_type": result.spatial.geometry_type,
                "visible": True,
                "source": "qcopilot_query_result",
                "is_ai": True,
                "result_id": result.result_id,
                "feature_endpoint": result.spatial.feature_endpoint,
            }
        return data

    @staticmethod
    def _permission(request: DataQueryRequest, resolved: Any) -> PermissionContext:
        allowed_tables = [
            f"{table.schema_name}.{table.table}" for table in resolved.tables
        ]
        sensitive_access = (
            "sensitive_data_access" in request.permissions or "*" in request.permissions
        )
        allowed_columns = {}
        for table in resolved.tables:
            allowed = [
                column.column
                for column in table.columns
                if column.queryable and (not column.sensitive or sensitive_access)
            ]
            if any(column.column == "project_id" for column in table.columns):
                allowed.append("project_id")
            allowed_columns[f"{table.schema_name}.{table.table}"] = list(dict.fromkeys(allowed))
        return PermissionContext(
            user_id=request.user_id or "system",
            project_id=request.project_id or "",
            allowed_data_sources=[resolved.data_source_id or ""],
            allowed_tables=allowed_tables,
            allowed_layers=resolved.candidate_layers,
            allowed_columns=allowed_columns,
            sensitive_data_access=sensitive_access,
        )

    @staticmethod
    def _geometry_srid(resolved: Any) -> int | None:
        for table in resolved.tables:
            for column in table.columns:
                if column.geometry_type and column.srid:
                    return column.srid
        return None
