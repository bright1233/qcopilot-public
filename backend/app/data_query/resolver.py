from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.data_query.catalog import DataSourceCatalog, SchemaRegistry
from app.data_query.crs import CRSResolver
from app.data_query.intent import QueryIntent
from app.data_query.retriever import RetrievedTable, SchemaRetriever


class ResolvedColumn(BaseModel):
    table: str
    column: str
    data_type: str
    queryable: bool
    sensitive: bool
    unit: str | None = None
    geometry_type: str | None = None
    srid: int | None = None


class ResolvedTable(BaseModel):
    schema_name: str
    table: str
    aliases: list[str] = Field(default_factory=list)
    columns: list[ResolvedColumn] = Field(default_factory=list)
    feature_count_estimate: int | None = None
    extent: list[float] | None = None


class ResolvedDataContext(BaseModel):
    data_source_id: str | None = None
    tables: list[ResolvedTable] = Field(default_factory=list)
    candidate_layers: list[str] = Field(default_factory=list)
    geometry_context: dict[str, Any] = Field(default_factory=dict)
    ambiguity: bool = False
    ambiguity_reason: str | None = None


class DataSourceResolver:
    def __init__(
        self,
        catalog: DataSourceCatalog | None = None,
        registry: SchemaRegistry | None = None,
        retriever: SchemaRetriever | None = None,
        crs_resolver: CRSResolver | None = None,
    ) -> None:
        self.catalog = catalog or DataSourceCatalog()
        self.registry = registry or SchemaRegistry()
        self.retriever = retriever or SchemaRetriever(self.registry)
        self.crs_resolver = crs_resolver or CRSResolver()

    def resolve(
        self,
        intent: QueryIntent,
        *,
        data_source_id: str | None = None,
        selected_layers: list[str] | None = None,
        visible_layers: list[str] | None = None,
        current_map_extent: dict[str, Any] | None = None,
        permission_context: dict[str, Any] | None = None,
    ) -> ResolvedDataContext:
        source_id, reasons = self._resolve_source(intent, data_source_id)
        if source_id is None:
            return ResolvedDataContext(ambiguity=True, ambiguity_reason="；".join(reasons))

        permissions = set((permission_context or {}).get("permissions", []))
        include_sensitive = bool({"*", "sensitive_data_access"}.intersection(permissions))
        retrieved = self.retriever.retrieve(
            intent,
            source_id,
            include_sensitive=include_sensitive,
        )
        tables = [self._resolve_table(table) for table in retrieved.tables]
        if not tables and intent.query_type != "metadata":
            reasons.append("没有找到与查询意图匹配的可查询表")
        self._validate_requested_fields(
            intent,
            tables,
            reasons,
            include_sensitive=include_sensitive,
        )
        geometry_context = self._geometry_context(
            intent,
            tables,
            selected_layers=selected_layers,
            visible_layers=visible_layers,
            current_map_extent=current_map_extent,
        )
        if geometry_context.get("missing_map_extent"):
            reasons.append("查询要求当前地图范围，但未提供 map extent")
        self._resolve_crs(intent, tables, geometry_context, reasons)
        ambiguity = bool(reasons)
        return ResolvedDataContext(
            data_source_id=source_id,
            tables=tables,
            candidate_layers=[table.table for table in tables],
            geometry_context=geometry_context,
            ambiguity=ambiguity,
            ambiguity_reason="；".join(dict.fromkeys(reasons)) if ambiguity else None,
        )

    def _resolve_source(
        self, intent: QueryIntent, explicit_id: str | None
    ) -> tuple[str | None, list[str]]:
        reasons = list(intent.ambiguities)
        if explicit_id:
            source = self.catalog.get(explicit_id)
            if source is None:
                return None, [*reasons, "指定数据源不存在"]
            if not source.read_only or source.status != "active":
                return None, [*reasons, "指定数据源不是 active read-only 数据源"]
            if intent.project_id and intent.project_id not in (source.project_scope_json or []):
                return None, [*reasons, "当前项目不在指定数据源的项目范围内"]
            return explicit_id, reasons

        sources = [
            source
            for source in self.catalog.list()
            if source["status"] == "active"
            and source["read_only"]
            and (intent.query_type == "metadata" or intent.project_id in source["project_scope"])
        ]
        if len(sources) == 1:
            return sources[0]["id"], reasons
        if not sources:
            reasons.append("没有可用于当前项目的 active read-only 数据源")
        else:
            reasons.append("匹配到多个数据源，需要用户选择")
        return None, reasons

    @staticmethod
    def _resolve_table(table: RetrievedTable) -> ResolvedTable:
        return ResolvedTable(
            schema_name=table.schema_name,
            table=table.table,
            aliases=table.aliases,
            columns=[
                ResolvedColumn(
                    table=table.table,
                    column=column.column,
                    data_type=column.data_type,
                    queryable=column.queryable,
                    sensitive=column.sensitive,
                    unit=column.unit,
                    geometry_type=column.geometry_type,
                    srid=column.srid,
                )
                for column in table.columns
            ],
            feature_count_estimate=table.feature_count_estimate,
            extent=table.extent,
        )

    @staticmethod
    def _validate_requested_fields(
        intent: QueryIntent,
        tables: list[ResolvedTable],
        reasons: list[str],
        *,
        include_sensitive: bool = False,
    ) -> None:
        requested = {value.lower() for value in intent.requested_fields}
        requested.update(item.field_hint.lower() for item in intent.filters)
        requested.update(value.lower() for value in intent.group_by)
        if not requested:
            return
        available = {
            column.column.lower()
            for table in tables
            for column in table.columns
            if column.queryable and (include_sensitive or not column.sensitive)
        }
        missing = sorted(value for value in requested if value not in available)
        if missing:
            reasons.append(f"字段未在 Schema Registry 中解析: {', '.join(missing)}")

    def _geometry_context(
        self,
        intent: QueryIntent,
        tables: list[ResolvedTable],
        *,
        selected_layers: list[str] | None,
        visible_layers: list[str] | None,
        current_map_extent: dict[str, Any] | None,
    ) -> dict[str, Any]:
        context: dict[str, Any] = {
            "selected_layers": selected_layers or [],
            "visible_layers": visible_layers or [],
        }
        if intent.region_candidates:
            region = intent.region_candidates[0]
            context["region_filter"] = {
                "id": region.get("id"),
                "name": region.get("name"),
                "geometry": region.get("geometry"),
                "srid": (region.get("metadata") or {}).get("srid"),
                "source_table": region.get("source_table"),
                "source_id": region.get("source_id"),
                "confidence": region.get("confidence"),
            }
        if current_map_extent:
            context["map_extent"] = current_map_extent
        spatial = intent.spatial_relation
        if spatial:
            context["relation"] = spatial.relation
            context["geometry_source"] = spatial.geometry_source
            geometry_columns = [
                {"table": table.table, "column": column.column, "srid": column.srid}
                for table in tables
                for column in table.columns
                if column.geometry_type
            ]
            context["geometry_columns"] = geometry_columns
            if spatial.relation == "bbox" and not current_map_extent:
                context["missing_map_extent"] = True
        return context

    def _resolve_crs(
        self,
        intent: QueryIntent,
        tables: list[ResolvedTable],
        geometry_context: dict[str, Any],
        reasons: list[str],
    ) -> None:
        spatial = intent.spatial_relation
        if spatial is None:
            return
        srids = {
            column.srid
            for table in tables
            for column in table.columns
            if column.geometry_type and column.srid
        }
        if not srids:
            reasons.append("空间查询没有可用的 geometry/SRID 元数据")
            return
        if len(srids) > 1:
            reasons.append("空间查询匹配到多个 SRID，需要明确目标 CRS")
            return
        resolution = self.crs_resolver.resolve(
            source_srid=next(iter(srids)),
            target_srid=spatial.target_crs,
            operation=spatial.relation,
            distance=spatial.distance,
            distance_unit=spatial.distance_unit,
        )
        geometry_context["crs_resolution"] = resolution.model_dump()
        if not resolution.allowed:
            reasons.append(resolution.reason)
