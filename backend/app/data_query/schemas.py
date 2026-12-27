from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class DataSourceRead(BaseModel):
    id: str
    name: str
    type: str
    status: str
    read_only: bool
    project_scope: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class DataSourceCreate(BaseModel):
    model_config = {"extra": "forbid"}

    name: str = Field(min_length=1, max_length=255)
    type: str = Field(min_length=1, max_length=64)
    connection_ref: str = Field(min_length=1, max_length=255)
    project_scope: list[str] = Field(default_factory=list, max_length=100)
    read_only: bool = True


class DataSourceUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    name: str | None = Field(default=None, min_length=1, max_length=255)
    connection_ref: str | None = Field(default=None, min_length=1, max_length=255)
    project_scope: list[str] | None = Field(default=None, max_length=100)
    read_only: bool | None = None
    status: Literal["active", "disabled"] | None = None


class DataSourceConnectionTestRead(BaseModel):
    """Non-secret result of a server-side data source health check."""

    data_source_id: str
    status: Literal["healthy", "unavailable", "disabled"]
    checked_at: datetime
    latency_ms: float | None = None
    error_code: str | None = None
    message: str


class SchemaColumnRead(BaseModel):
    column: str
    data_type: str
    nullable: bool
    primary_key: bool
    comment: str | None = None
    semantic_aliases: list[str] = Field(default_factory=list)
    unit: str | None = None
    domain: dict[str, Any] = Field(default_factory=dict)
    queryable: bool
    sensitive: bool
    geometry_column: str | None = None
    geometry_type: str | None = None
    srid: int | None = None
    coordinate_dimension: int | None = None
    spatial_index: bool = False
    extent: list[float] | None = None
    feature_count_estimate: int | None = None


class SchemaTableRead(BaseModel):
    schema_name: str = Field(alias="schema")
    table: str
    project_ids: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    columns: list[SchemaColumnRead] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class SchemaRegistryRead(BaseModel):
    data_source_id: str
    schema_version: str
    refreshed_at: datetime | None = None
    tables: list[SchemaTableRead] = Field(default_factory=list)


class SchemaRefreshRequest(BaseModel):
    mode: Literal["full", "incremental", "manual"] = "full"
    schema_name: str | None = None


class SchemaRefreshResult(BaseModel):
    data_source_id: str
    mode: str
    schema_version: str
    table_count: int
    column_count: int
    refreshed_at: datetime
