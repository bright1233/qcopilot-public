from __future__ import annotations

import json
import re
import time
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.data_query.guard import GuardReport, PermissionContext, SQLGuard
from app.data_query.sql import SQLCandidate
from app.db.session import build_engine


class QueryCost(BaseModel):
    total_cost: float
    estimated_rows: int
    plan_width: int | None = None
    node_type: str | None = None


class RawQueryExecution(BaseModel):
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    execution_ms: int
    cost: QueryCost
    guard: GuardReport
    warnings: list[str] = Field(default_factory=list)


class QueryCostError(ValueError):
    pass


class QueryExecutionError(RuntimeError):
    pass


_SAFE_ROLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class QueryCostGuard:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def inspect(self, connection: Any, candidate: SQLCandidate) -> QueryCost:
        explain_sql = f"EXPLAIN (FORMAT JSON) {candidate.sql}"
        result = connection.execute(text(explain_sql), candidate.params).scalar_one()
        payload = result
        if isinstance(payload, str):
            payload = json.loads(payload)
        plan = payload[0]["Plan"]
        cost = QueryCost(
            total_cost=float(plan.get("Total Cost", 0)),
            estimated_rows=int(plan.get("Plan Rows", 0)),
            plan_width=int(plan.get("Plan Width", 0)),
            node_type=plan.get("Node Type"),
        )
        if cost.total_cost > self.settings.query_max_plan_cost:
            raise QueryCostError(
                f"query plan cost {cost.total_cost} exceeds {self.settings.query_max_plan_cost}"
            )
        if cost.estimated_rows > self.settings.query_max_estimated_rows:
            raise QueryCostError(
                f"estimated rows {cost.estimated_rows} exceeds "
                f"{self.settings.query_max_estimated_rows}"
            )
        return cost


class ReadOnlyQueryExecutor:
    """Execute only a freshly guarded candidate in a read-only transaction."""

    def __init__(
        self,
        database_url: str | None = None,
        guard: SQLGuard | None = None,
        cost_guard: QueryCostGuard | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.engine = build_engine(database_url or self.settings.stage4_database_url)
        self.guard = guard or SQLGuard(self.settings)
        self.cost_guard = cost_guard or QueryCostGuard(self.settings)

    def execute(
        self,
        candidate: SQLCandidate,
        *,
        permission: PermissionContext,
        data_source_id: str,
    ) -> RawQueryExecution:
        guard_report = self.guard.validate(
            candidate,
            permission=permission,
            data_source_id=data_source_id,
        )
        started = time.perf_counter()
        try:
            with self.engine.connect() as connection:
                with connection.begin():
                    connection.execute(text("SET TRANSACTION READ ONLY"))
                    if self.settings.stage4_query_role:
                        if not _SAFE_ROLE.fullmatch(self.settings.stage4_query_role):
                            raise QueryExecutionError("unsafe Stage 4 query role identifier")
                        connection.execute(
                            text(f'SET LOCAL ROLE "{self.settings.stage4_query_role}"')
                        )
                    # The setting is required even when a deployment has not
                    # configured a dedicated query role.  Stage 4 RLS policies
                    # use it as the database-level tenant boundary.
                    connection.execute(
                        text(
                            "SELECT set_config('qcopilot.project_id', "
                            ":project_id, true)"
                        ),
                        {"project_id": permission.project_id},
                    )
                    connection.execute(
                        text(
                            f"SET LOCAL statement_timeout = "
                            f"'{self.settings.query_statement_timeout_ms}ms'"
                        )
                    )
                    connection.execute(text("SET LOCAL lock_timeout = '2000ms'"))
                    cost = self.cost_guard.inspect(connection, candidate)
                    result = connection.execute(text(candidate.sql), candidate.params)
                    columns = list(result.keys())
                    rows = [dict(row._mapping) for row in result.fetchall()]
        except QueryCostError:
            raise
        except Exception as exc:
            raise QueryExecutionError(f"read-only query failed: {type(exc).__name__}") from exc
        return RawQueryExecution(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=guard_report.limit is not None and len(rows) >= guard_report.limit,
            execution_ms=round((time.perf_counter() - started) * 1000),
            cost=cost,
            guard=guard_report,
        )
