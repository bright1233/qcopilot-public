from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.data_query.plan import DataQueryPlan, ResolvedFilter, SpatialPlan
from app.data_query.resolver import ResolvedDataContext, ResolvedTable

_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SQLCandidate(BaseModel):
    sql: str
    params: dict[str, Any] = Field(default_factory=dict)
    dialect: Literal["postgres"] = "postgres"
    referenced_tables: list[str] = Field(default_factory=list)
    referenced_columns: list[str] = Field(default_factory=list)
    generated_by: str = "deterministic_builder"


def _quote(value: str) -> str:
    if not _SAFE_IDENTIFIER.fullmatch(value):
        raise ValueError(f"unsafe SQL identifier: {value}")
    return f'"{value}"'


class DeterministicSQLBuilder:
    """Build parameterized Postgres/PostGIS SQL from a validated plan."""

    def build(self, plan: DataQueryPlan, context: ResolvedDataContext) -> SQLCandidate:
        base = self._table(context, plan.base_table)
        base_ref = f"{_quote(base.schema_name)}.{_quote(base.table)}"
        aliases = {base.table: "base"}
        if plan.spatial_plan and plan.spatial_plan.target_table:
            aliases[plan.spatial_plan.target_table] = "target"
        from_sql = f"FROM {base_ref} AS base"
        referenced_tables = [f"{base.schema_name}.{base.table}"]
        referenced_columns: set[str] = set()
        params: dict[str, Any] = {}

        join_sql, join_tables, join_columns = self._join(plan.spatial_plan, context)
        from_sql += join_sql
        referenced_tables.extend(join_tables)
        referenced_columns.update(join_columns)
        if plan.spatial_plan and plan.spatial_plan.relation == "dwithin":
            if plan.spatial_plan.distance_meters is None:
                raise ValueError("dwithin plan is missing distance resolution")
            params["p_distance_meters"] = plan.spatial_plan.distance_meters
        select_sql = self._select(plan, base, referenced_columns)
        where_parts = self._filters(plan.filters, aliases, params, referenced_columns)
        spatial_where = self._spatial_where(plan.spatial_plan, params, referenced_columns)
        if spatial_where:
            where_parts.append(spatial_where)
        where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
        group_sql = ""
        if plan.group_by:
            group_sql = "GROUP BY " + ", ".join(
                f'base.{_quote(column)}' for column in plan.group_by
            )
            referenced_columns.update(plan.group_by)
        order_sql = ""
        if plan.order_by:
            order_sql = "ORDER BY " + ", ".join(
                f'{_quote_alias(order.table, aliases)}.{_quote(order.column)} '
                f'{order.direction.upper()}'
                for order in plan.order_by
            )
            referenced_columns.update(order.column for order in plan.order_by)
        elif plan.spatial_plan and plan.spatial_plan.relation == "nearest":
            order_sql = 'ORDER BY ST_Distance(base."geom", target."geom") ASC'
            referenced_columns.update({"geom"})
        params["p_limit"] = plan.limit
        sql = " ".join(
            part
            for part in (
                f"SELECT {select_sql}",
                from_sql,
                where_sql,
                group_sql,
                order_sql,
                "LIMIT :p_limit",
            )
            if part
        )
        return SQLCandidate(
            sql=sql,
            params=params,
            referenced_tables=referenced_tables,
            referenced_columns=sorted(referenced_columns),
        )

    @staticmethod
    def _table(context: ResolvedDataContext, table_name: str) -> ResolvedTable:
        for table in context.tables:
            if table.table == table_name:
                return table
        raise ValueError(f"table is not in resolved context: {table_name}")

    def _select(
        self,
        plan: DataQueryPlan,
        base: ResolvedTable,
        referenced_columns: set[str],
    ) -> str:
        expressions: list[str] = []
        for projection in plan.projections:
            if projection.aggregate:
                column = f'base.{_quote(projection.column)}' if projection.column else "*"
                expression = f"{projection.aggregate.upper()}({column})"
            else:
                if not projection.column or not self._has_column(base, projection.column):
                    raise ValueError(
                        "projection column is not in resolved context: "
                        f"{projection.column}"
                    )
                referenced_columns.add(projection.column)
                if plan.expected_geometry and self._is_geometry(base, projection.column):
                    expression = f'ST_AsGeoJSON(base.{_quote(projection.column)})'
                    if not projection.alias:
                        expression += f" AS {_quote(projection.column)}"
                else:
                    expression = f'base.{_quote(projection.column)}'
            if projection.alias:
                expression += f" AS {_quote(projection.alias)}"
            expressions.append(expression)
        if not expressions:
            raise ValueError("query plan must contain at least one projection")
        return ", ".join(expressions)

    def _join(
        self,
        spatial: SpatialPlan | None,
        context: ResolvedDataContext,
    ) -> tuple[str, list[str], set[str]]:
        if not spatial or not spatial.target_table:
            return "", [], set()
        target = self._table(context, spatial.target_table)
        if not spatial.target_geometry:
            raise ValueError("spatial join target has no geometry column")
        target_ref = f"{_quote(target.schema_name)}.{_quote(target.table)}"
        left = f'base.{_quote(spatial.source_geometry)}'
        right = f'target.{_quote(spatial.target_geometry)}'
        if spatial.relation == "dwithin":
            if not spatial.target_srid or spatial.distance_meters is None:
                raise ValueError("dwithin plan is missing CRS or distance resolution")
            predicate = (
                f"ST_DWithin(ST_Transform({left}, {spatial.target_srid}), "
                f"ST_Transform({right}, {spatial.target_srid}), :p_distance_meters)"
            )
        elif spatial.relation == "intersects":
            predicate = f"ST_Intersects({left}, {right})"
        elif spatial.relation == "within":
            predicate = f"ST_Within({left}, {right})"
        elif spatial.relation == "contains":
            predicate = f"ST_Contains({left}, {right})"
        elif spatial.relation == "nearest":
            predicate = "TRUE"
        else:
            raise ValueError(f"unsupported spatial join relation: {spatial.relation}")
        return (
            f" JOIN {target_ref} AS target ON {predicate}",
            [f"{target.schema_name}.{target.table}"],
            {spatial.source_geometry, spatial.target_geometry},
        )

    @staticmethod
    def _filters(
        filters: list[ResolvedFilter],
        aliases: dict[str, str],
        params: dict[str, Any],
        referenced_columns: set[str],
    ) -> list[str]:
        parts: list[str] = []
        for index, item in enumerate(filters, start=1):
            alias = aliases.get(item.table, "base")
            column = f'{alias}.{_quote(item.column)}'
            referenced_columns.add(item.column)
            if item.operator in {"is_null", "is_not_null"}:
                parts.append(f"{column} IS {'NOT ' if item.operator == 'is_not_null' else ''}NULL")
                continue
            if item.operator == "between":
                first, second = f"p_{index}_1", f"p_{index}_2"
                params[first], params[second] = item.value, item.value2
                parts.append(f"{column} BETWEEN :{first} AND :{second}")
                continue
            if item.operator == "in":
                values = list(item.value or [])
                names = []
                for value_index, value in enumerate(values):
                    name = f"p_{index}_{value_index}"
                    params[name] = value
                    names.append(f":{name}")
                parts.append(f"{column} IN ({', '.join(names)})")
                continue
            name = "p_project_id" if item.column == "project_id" else f"p_{index}"
            params[name] = item.value
            operator = {
                "eq": "=",
                "ne": "<>",
                "gt": ">",
                "gte": ">=",
                "lt": "<",
                "lte": "<=",
                "like": "LIKE",
            }.get(item.operator)
            if not operator:
                raise ValueError(f"unsupported filter operator: {item.operator}")
            parts.append(f"{column} {operator} :{name}")
        return parts

    @staticmethod
    def _spatial_where(
        spatial: SpatialPlan | None,
        params: dict[str, Any],
        referenced_columns: set[str],
    ) -> str | None:
        if spatial and spatial.target_table is None and spatial.target_geometry_wkt:
            params["p_region_wkt"] = spatial.target_geometry_wkt
            referenced_columns.add(spatial.source_geometry)
            target_srid = spatial.target_srid or 4326
            region_geom = f"ST_GeomFromText(:p_region_wkt, {target_srid})"
            source_geom = f"base.{_quote(spatial.source_geometry)}"
            if spatial.source_srid and spatial.source_srid != target_srid:
                source_geom = f"ST_Transform({source_geom}, {target_srid})"
            if spatial.relation == "within":
                return f"ST_Within({source_geom}, {region_geom})"
            if spatial.relation == "intersects":
                return f"ST_Intersects({source_geom}, {region_geom})"
            if spatial.relation == "contains":
                return f"ST_Contains({source_geom}, {region_geom})"
            if spatial.relation == "dwithin":
                if spatial.distance_meters is None:
                    raise ValueError("dwithin plan is missing distance resolution")
                params["p_distance_meters"] = spatial.distance_meters
                return (
                    f"ST_DWithin(ST_Transform({source_geom}, {target_srid}), "
                    f"ST_Transform({region_geom}, {target_srid}), :p_distance_meters)"
                )
            raise ValueError(f"unsupported region spatial relation: {spatial.relation}")
        if not spatial or spatial.relation != "bbox" or not spatial.bbox:
            if spatial and spatial.relation == "dwithin" and spatial.target_table is None:
                if spatial.distance_meters is None:
                    raise ValueError("dwithin plan is missing distance resolution")
                params["p_distance_meters"] = spatial.distance_meters
            return None
        params.update(
            {
                "p_bbox_xmin": spatial.bbox["xmin"],
                "p_bbox_ymin": spatial.bbox["ymin"],
                "p_bbox_xmax": spatial.bbox["xmax"],
                "p_bbox_ymax": spatial.bbox["ymax"],
            }
        )
        referenced_columns.add(spatial.source_geometry)
        envelope = (
            "ST_MakeEnvelope(:p_bbox_xmin, :p_bbox_ymin, :p_bbox_xmax, "
            f":p_bbox_ymax, {spatial.bbox_srid or 4326})"
        )
        return f"ST_Intersects(base.{_quote(spatial.source_geometry)}, {envelope})"

    @staticmethod
    def _has_column(table: ResolvedTable, column: str) -> bool:
        return any(item.column == column and item.queryable for item in table.columns)

    @staticmethod
    def _is_geometry(table: ResolvedTable, column: str) -> bool:
        return any(item.column == column and item.geometry_type for item in table.columns)


def _quote_alias(table: str, aliases: dict[str, str]) -> str:
    return aliases.get(table, "base")
