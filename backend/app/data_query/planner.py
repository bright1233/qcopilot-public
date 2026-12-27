from __future__ import annotations

from app.core.config import Settings, get_settings
from app.data_query.intent import QueryIntent
from app.data_query.plan import (
    DataQueryPlan,
    JoinPlan,
    OrderPlan,
    ProjectionPlan,
    QueryPlanningError,
    ResolvedFilter,
    SpatialPlan,
)
from app.data_query.resolver import ResolvedDataContext, ResolvedTable


class DataQueryPlanner:
    """Convert resolved intent/context into a bounded, inspectable query plan."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def plan(self, intent: QueryIntent, context: ResolvedDataContext) -> DataQueryPlan:
        if context.ambiguity:
            raise QueryPlanningError(context.ambiguity_reason or "query context is ambiguous")
        if not context.data_source_id or not context.tables:
            raise QueryPlanningError("no resolved data source or table")
        base = self._base_table(intent, context.tables)
        spatial = self._spatial_plan(intent, context, base)
        filters = self._filters(intent, base)
        filters.append(
            ResolvedFilter(
                table=base.table,
                column="project_id",
                operator="eq",
                value=intent.project_id,
            )
        )
        if spatial and spatial.target_table:
            filters.append(
                ResolvedFilter(
                    table=spatial.target_table,
                    column="project_id",
                    operator="eq",
                    value=intent.project_id,
                )
            )
        projections = self._projections(intent, base, spatial)
        joins = self._joins(spatial, base)
        group_by = [field for field in intent.group_by if self._has_column(base, field)]
        if intent.group_by and len(group_by) != len(intent.group_by):
            raise QueryPlanningError("group by field is not present in the resolved schema")
        if intent.aggregation_requested and not group_by:
            projections = [ProjectionPlan(aggregate="count", alias="count")]
        elif intent.aggregation_requested:
            projections.append(ProjectionPlan(aggregate="count", alias="count"))
        order_by = [
            OrderPlan(table=base.table, column=order.field_hint, direction=order.direction)
            for order in intent.order_by
            if self._has_column(base, order.field_hint)
        ]
        requested_limit = intent.requested_limit or self.settings.data_query_default_limit
        limit = min(requested_limit, self.settings.data_query_max_limit)
        return DataQueryPlan(
            query_type=intent.query_type,
            data_source_id=context.data_source_id,
            base_table=base.table,
            joins=joins,
            projections=projections,
            filters=filters,
            spatial_plan=spatial,
            group_by=group_by,
            order_by=order_by,
            limit=limit,
            output_type=intent.output_type,
            expected_geometry=any(column.geometry_type for column in base.columns)
            and not intent.aggregation_requested
            and (intent.query_type in {"spatial", "hybrid"} or intent.output_type == "layer"),
            explanation="由 QueryIntent、Schema Registry 和项目范围约束生成的只读查询计划",
        )

    @staticmethod
    def _base_table(intent: QueryIntent, tables: list[ResolvedTable]) -> ResolvedTable:
        for hint in intent.target_entities + intent.target_layer_hints:
            for table in tables:
                if table.table == hint:
                    return table
        return tables[0]

    @staticmethod
    def _has_column(table: ResolvedTable, column: str) -> bool:
        return any(item.column == column and item.queryable for item in table.columns)

    def _filters(self, intent: QueryIntent, base: ResolvedTable) -> list[ResolvedFilter]:
        filters: list[ResolvedFilter] = []
        for item in intent.filters:
            if not self._has_column(base, item.field_hint):
                raise QueryPlanningError(f"filter field is not queryable: {item.field_hint}")
            filters.append(
                ResolvedFilter(
                    table=base.table,
                    column=item.field_hint,
                    operator=item.operator,
                    value=item.value,
                    value2=item.value2,
                )
            )
        return filters

    @staticmethod
    def _projections(
        intent: QueryIntent,
        base: ResolvedTable,
        spatial: SpatialPlan | None,
    ) -> list[ProjectionPlan]:
        requested = [
            field
            for field in intent.requested_fields
            if any(column.column == field and column.queryable for column in base.columns)
        ]
        if requested:
            columns = requested
        else:
            columns = [
                column.column
                for column in base.columns
                if column.queryable and column.column in {"id", "name", "project_id"}
            ]
            if not columns:
                columns = [column.column for column in base.columns if column.queryable][:5]
        if spatial or intent.output_type == "layer":
            geometry = next(
                (column.column for column in base.columns if column.geometry_type),
                None,
            )
            if geometry and geometry not in columns:
                columns.append(geometry)
        return [ProjectionPlan(column=column) for column in columns]

    def _spatial_plan(
        self,
        intent: QueryIntent,
        context: ResolvedDataContext,
        base: ResolvedTable,
    ) -> SpatialPlan | None:
        relation = intent.spatial_relation
        if relation is None:
            return None
        source_geometry = next(
            (column.column for column in base.columns if column.geometry_type), None
        )
        if not source_geometry:
            raise QueryPlanningError(f"table has no geometry column: {base.table}")
        resolution = context.geometry_context.get("crs_resolution", {})
        if relation.relation == "bbox":
            extent = context.geometry_context.get("map_extent")
            if not extent:
                raise QueryPlanningError("bbox query requires map extent")
            return SpatialPlan(
                relation="bbox",
                source_table=base.table,
                source_geometry=source_geometry,
                target_srid=relation.target_crs or next(
                    column.srid for column in base.columns if column.geometry_type
                ),
                bbox={key: float(extent[key]) for key in ("xmin", "ymin", "xmax", "ymax")},
                bbox_srid=int(extent.get("srid") or resolution.get("target_srid") or 4490),
            )
        region_filter = context.geometry_context.get("region_filter")
        if region_filter and region_filter.get("geometry"):
            region_srid = region_filter.get("srid") or resolution.get("target_srid")
            source_srid = next(
                (column.srid for column in base.columns if column.column == source_geometry),
                None,
            )
            return SpatialPlan(
                relation=relation.relation,
                source_table=base.table,
                source_geometry=source_geometry,
                source_srid=source_srid,
                target_srid=int(region_srid) if region_srid else None,
                target_geometry_wkt=str(region_filter["geometry"]),
            )
        target = next(
            (table for table in context.tables if table.table != base.table), None
        )
        target_geometry = (
            next((column.column for column in target.columns if column.geometry_type), None)
            if target
            else None
        )
        return SpatialPlan(
            relation=relation.relation,
            source_table=base.table,
            source_geometry=source_geometry,
            target_table=target.table if target else None,
            target_geometry=target_geometry,
            target_srid=resolution.get("target_srid") or relation.target_crs,
            distance_meters=resolution.get("distance_meters"),
        )

    @staticmethod
    def _joins(spatial: SpatialPlan | None, base: ResolvedTable) -> list[JoinPlan]:
        if not spatial or not spatial.target_table or not spatial.target_geometry:
            return []
        return [
            JoinPlan(
                table=spatial.target_table,
                alias="target",
                on="spatial_relation",
                relation=spatial.relation,
            )
        ]
