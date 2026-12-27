from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.data_query.catalog import COLUMN_ALIASES, COLUMN_UNITS, TABLE_ALIASES
from app.data_query.domain_catalog import CompanyDictionary, parse_company_dictionary
from app.data_query.region_catalog import spatial_region_catalog

QueryType = Literal["attribute", "aggregate", "spatial", "hybrid", "metadata"]
FilterOperator = Literal[
    "eq",
    "ne",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "between",
    "like",
    "is_null",
    "is_not_null",
]
OutputType = Literal["text", "table", "statistics", "layer", "auto"]


class FilterCondition(BaseModel):
    field_hint: str
    operator: FilterOperator
    value: Any | None = None
    value2: Any | None = None
    unit: str | None = None


class SpatialRelation(BaseModel):
    relation: Literal[
        "intersects",
        "within",
        "contains",
        "dwithin",
        "bbox",
        "nearest",
    ]
    source_layer_hint: str | None = None
    target_layer_hint: str | None = None
    distance: float | None = Field(default=None, gt=0)
    distance_unit: Literal["m", "km"] | None = None
    geometry_source: Literal[
        "layer",
        "selected_feature",
        "drawn_geometry",
        "map_extent",
    ] | None = None
    geometry_id: str | None = None
    target_crs: int | None = Field(default=None, ge=1)


class OrderSpec(BaseModel):
    field_hint: str
    direction: Literal["asc", "desc"] = "asc"


class QueryIntent(BaseModel):
    query_type: QueryType
    project_id: str | None = None
    target_entities: list[str] = Field(default_factory=list)
    target_layer_hints: list[str] = Field(default_factory=list)
    region_hints: list[str] = Field(default_factory=list)
    region_candidates: list[dict[str, Any]] = Field(default_factory=list)
    region_confidence: float = Field(default=0.0, ge=0, le=1)
    requested_fields: list[str] = Field(default_factory=list)
    filters: list[FilterCondition] = Field(default_factory=list)
    spatial_relation: SpatialRelation | None = None
    aggregation_requested: bool = False
    group_by: list[str] = Field(default_factory=list)
    order_by: list[OrderSpec] = Field(default_factory=list)
    requested_limit: int | None = Field(default=None, ge=1, le=1000)
    output_type: OutputType = "auto"
    confidence: float = Field(ge=0, le=1)
    ambiguities: list[str] = Field(default_factory=list)


_NUMBER = r"(\d+(?:\.\d+)?)"
_COMPARISON = re.compile(
    rf"(?P<field>au|金|gold|ag|银|silver|cu|铜|copper|概率|probability)\s*"
    rf"(?P<operator>>=|大于等于|不少于|<=|小于等于|不超过|>|大于|高于|<|小于|低于|=|等于)?\s*"
    rf"(?P<value>{_NUMBER})\s*(?P<unit>ppb|ppm|km|公里|米|m)?",
    re.IGNORECASE,
)
_LIMIT = re.compile(r"(?:前|最多|限制|limit\s*)(\d+)\s*(?:条|个|行)?", re.IGNORECASE)


def _normalize_operator(operator: str | None) -> FilterOperator:
    return {
        ">=": "gte",
        "大于等于": "gte",
        "不少于": "gte",
        "<=": "lte",
        "小于等于": "lte",
        "不超过": "lte",
        ">": "gt",
        "大于": "gt",
        "高于": "gt",
        "<": "lt",
        "小于": "lt",
        "低于": "lt",
        "=": "eq",
        "等于": "eq",
    }.get(operator or "", "eq")


def _field_hint(value: str) -> str:
    lowered = value.lower()
    if lowered in {"au", "gold", "金"}:
        return "au_ppb"
    if lowered in {"ag", "silver", "银"}:
        return "ag_ppm"
    if lowered in {"cu", "copper", "铜"}:
        return "cu_ppm"
    if lowered in {"概率", "probability"}:
        return "probability"
    return value


def _unit(value: str | None, field: str) -> str | None:
    if value:
        return {"公里": "km", "米": "m"}.get(value.lower(), value.lower())
    for (_table, column), unit in COLUMN_UNITS.items():
        if column == field:
            return unit
    return None


def _entity_hints(question: str) -> list[str]:
    lowered = question.lower()
    matches: list[str] = []
    for table, aliases in TABLE_ALIASES.items():
        if table in lowered or any(alias.lower() in lowered for alias in aliases):
            matches.append(table)
    for table in _company_dictionary().tables:
        candidates = [table.name, table.physical_table, *table.data_types, *table.semantics]
        if any(candidate and candidate.lower() in lowered for candidate in candidates):
            if table.physical_table not in matches:
                matches.append(table.physical_table)
    return matches


def _field_hints(question: str, entity_hints: list[str] | None = None) -> list[str]:
    lowered = question.lower()
    fields: list[str] = []
    for (_table, column), aliases in COLUMN_ALIASES.items():
        if (
            column == "au_ppb"
            and "金" in lowered
            and not any(token in lowered for token in ("au", "金含量", "金异常", "ppb"))
        ):
            continue
        if column in lowered or any(alias.lower() in lowered for alias in aliases):
            if column not in fields:
                fields.append(column)
    matched_entities = {value.lower() for value in (entity_hints or [])}
    for table in _company_dictionary().tables:
        table_candidates = {
            table.name.lower(),
            table.physical_table.lower(),
            *(item.lower() for item in table.data_types),
            *(item.lower() for item in table.semantics),
        }
        if matched_entities and not table_candidates.intersection(matched_entities):
            continue
        for field in table.fields:
            aliases = [field.name, field.semantic, *field.aliases]
            # Very short physical codes (A, B, P, U, ...) are common in the
            # legacy geology schema and must not become substring matches for
            # ordinary English/Chinese questions.  The curated static alias
            # map handles short, high-value codes such as Au/Ag/Cu.
            useful = [
                alias
                for alias in aliases
                if alias
                and (
                    any("\u4e00" <= char <= "\u9fff" for char in alias)
                    or len(alias) >= 3
                )
            ]
            if any(alias.lower() in lowered for alias in useful):
                if field.physical_field not in fields:
                    fields.append(field.physical_field)
    return fields


@lru_cache(maxsize=1)
def _company_dictionary() -> CompanyDictionary:
    source = Path(__file__).resolve().parents[3] / "data" / "找矿字典带类型.md"
    if not source.exists():
        return CompanyDictionary(str(source), "unavailable", [])
    return parse_company_dictionary(source)


class QueryIntentParser:
    """Produce a safe structured intent before any planner or SQL component runs.

    The deterministic parser is intentionally conservative. A future real-LLM
    adapter may replace its extraction, but it must still validate this model.
    """

    def parse(self, question: str, *, project_id: str | None = None) -> QueryIntent:
        text = question.strip()
        lowered = text.lower()
        entities = _entity_hints(text)
        requested_fields = _field_hints(text, entities)
        filters: list[FilterCondition] = []
        for match in _COMPARISON.finditer(text):
            field = _field_hint(match.group("field"))
            filters.append(
                FilterCondition(
                    field_hint=field,
                    operator=_normalize_operator(match.group("operator")),
                    value=float(match.group("value")),
                    unit=_unit(match.group("unit"), field),
                )
            )

        spatial = self._spatial_relation(text, entities)
        region_matches = spatial_region_catalog.match_in_text(text, project_id=project_id)
        region_hints = [item.name for item in region_matches]
        region_candidates = [item.as_dict() for item in region_matches]
        region_confidence = region_matches[0].confidence if region_matches else 0.0
        if region_matches and spatial is None:
            region_srid = region_matches[0].metadata.get("srid")
            spatial = SpatialRelation(
                relation="within",
                target_layer_hint=entities[0] if entities else None,
                geometry_source="layer",
                target_crs=int(region_srid) if region_srid else None,
            )
        aggregate = any(
            token in lowered
            for token in ("统计", "数量", "计数", "平均", "最大", "最小", "总数", "分组")
        )
        metadata = any(
            token in lowered
            for token in ("字段", "表结构", "元数据", "数据源", "有哪些表", "图层列表")
        )
        if metadata:
            query_type: QueryType = "metadata"
        elif spatial and (filters or aggregate):
            query_type = "hybrid"
        elif spatial:
            query_type = "spatial"
        elif aggregate:
            query_type = "aggregate"
        else:
            query_type = "attribute"

        group_by = []
        if "矿种" in text or "不同矿种" in text:
            group_by.append("mineral_type")
        if "按" in text and "类型" in text:
            group_by.append("deposit_type")
        limit_match = _LIMIT.search(text)
        output_type: OutputType = "auto"
        if aggregate:
            output_type = "statistics"
        elif any(token in lowered for token in ("地图", "图层", "空间要素", "区域")):
            output_type = "layer"
        elif "prediction_zones" in entities:
            output_type = "layer"
        elif any(token in lowered for token in ("列出", "列表", "明细", "哪些")):
            output_type = "table"

        ambiguities: list[str] = []
        if not project_id:
            ambiguities.append("缺少当前项目上下文，不能安全限定项目范围")
        if not entities and not metadata:
            ambiguities.append("未识别到明确的数据实体")
        if any(token in lowered for token in ("异常数据", "异常点")) and len(entities) == 0:
            ambiguities.append("异常数据可能对应多个图层，需要用户选择")

        confidence = 0.95
        if ambiguities:
            confidence = 0.45
        if metadata:
            confidence = 0.9 if project_id else 0.55
        return QueryIntent(
            query_type=query_type,
            project_id=project_id,
            target_entities=entities,
            target_layer_hints=entities,
            region_hints=region_hints,
            region_candidates=region_candidates,
            region_confidence=region_confidence,
            requested_fields=requested_fields,
            filters=filters,
            spatial_relation=spatial,
            aggregation_requested=aggregate,
            group_by=group_by,
            requested_limit=int(limit_match.group(1)) if limit_match else None,
            output_type=output_type,
            confidence=confidence,
            ambiguities=ambiguities,
        )

    @staticmethod
    def _spatial_relation(question: str, entities: list[str]) -> SpatialRelation | None:
        lowered = question.lower()
        if any(token in lowered for token in ("当前地图范围", "地图范围", "bbox", "范围内")):
            return SpatialRelation(
                relation="bbox",
                target_layer_hint=entities[0] if entities else None,
                geometry_source="map_extent",
            )
        for token, relation in (
            ("相交", "intersects"),
            ("相交于", "intersects"),
            ("位于", "within"),
            ("包含", "contains"),
            ("最近", "nearest"),
        ):
            if token in question:
                return SpatialRelation(
                    relation=relation,
                    target_layer_hint=entities[0] if entities else None,
                    geometry_source="layer",
                )
        distance = re.search(rf"{_NUMBER}\s*(公里|km|米|m)\s*(?:内|附近|范围)", lowered)
        if distance:
            unit = {"公里": "km", "km": "km", "米": "m", "m": "m"}[distance.group(2)]
            return SpatialRelation(
                relation="dwithin",
                target_layer_hint=entities[0] if entities else None,
                distance=float(distance.group(1)),
                distance_unit=unit,
                geometry_source="layer",
            )
        return None
