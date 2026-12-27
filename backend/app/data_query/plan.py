from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class JoinPlan(BaseModel):
    table: str
    alias: str
    on: str
    relation: str


class ProjectionPlan(BaseModel):
    column: str | None = None
    alias: str | None = None
    aggregate: Literal["count", "min", "max", "avg", "sum"] | None = None


class ResolvedFilter(BaseModel):
    table: str
    column: str
    operator: Literal[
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
    value: Any | None = None
    value2: Any | None = None


class OrderPlan(BaseModel):
    table: str
    column: str
    direction: Literal["asc", "desc"] = "asc"


class SpatialPlan(BaseModel):
    relation: Literal[
        "intersects",
        "within",
        "contains",
        "dwithin",
        "bbox",
        "nearest",
    ]
    source_table: str
    source_geometry: str
    source_srid: int | None = None
    target_table: str | None = None
    target_geometry: str | None = None
    target_srid: int | None = None
    distance_meters: float | None = None
    bbox: dict[str, float] | None = None
    bbox_srid: int | None = None
    target_geometry_wkt: str | None = None


class DataQueryPlan(BaseModel):
    query_type: str
    data_source_id: str
    base_table: str
    joins: list[JoinPlan] = Field(default_factory=list)
    projections: list[ProjectionPlan] = Field(default_factory=list)
    filters: list[ResolvedFilter] = Field(default_factory=list)
    spatial_plan: SpatialPlan | None = None
    group_by: list[str] = Field(default_factory=list)
    order_by: list[OrderPlan] = Field(default_factory=list)
    limit: int = Field(ge=1, le=2000)
    output_type: str
    expected_geometry: bool = False
    explanation: str


class QueryPlanningError(ValueError):
    pass
