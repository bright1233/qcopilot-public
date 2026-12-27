from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Layer(Base):
    __tablename__ = "layers"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(255))
    layer_type: Mapped[str] = mapped_column(String(32))
    visible: Mapped[bool] = mapped_column(Boolean, default=True)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)


class DataAsset(Base):
    __tablename__ = "data_assets"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    asset_type: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(255))
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="published")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DataSource(Base):
    __tablename__ = "data_sources"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    source_type: Mapped[str] = mapped_column(String(64), default="postgresql_postgis")
    connection_ref: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(32), default="active")
    read_only: Mapped[bool] = mapped_column(Boolean, default=True)
    project_scope_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SchemaRegistryEntry(Base):
    __tablename__ = "schema_registry"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    data_source_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("data_sources.id"), index=True
    )
    schema_name: Mapped[str] = mapped_column(String(128))
    table_name: Mapped[str] = mapped_column(String(128))
    column_name: Mapped[str] = mapped_column(String(128))
    data_type: Mapped[str] = mapped_column(String(128))
    nullable: Mapped[bool] = mapped_column(Boolean, default=True)
    primary_key: Mapped[bool] = mapped_column(Boolean, default=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    semantic_aliases_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    domain_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    project_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    layer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    queryable: Mapped[bool] = mapped_column(Boolean, default=True)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    geometry_column: Mapped[str | None] = mapped_column(String(128), nullable=True)
    geometry_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    srid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    coordinate_dimension: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spatial_index: Mapped[bool] = mapped_column(Boolean, default=False)
    extent_json: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    feature_count_estimate: Mapped[int | None] = mapped_column(Integer, nullable=True)
    schema_version: Mapped[str] = mapped_column(String(64), default="v1")
    refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "ix_schema_registry_source_table_column",
            "data_source_id",
            "schema_name",
            "table_name",
            "column_name",
            unique=True,
        ),
    )


class DataDictionaryTable(Base):
    """Structured semantic catalog imported from the company geology dictionary.

    The dictionary is intentionally kept separate from ``schema_registry``:
    schema_registry describes the physical database, while this table stores
    business names, question examples and domain routing hints used before a
    query is compiled.
    """

    __tablename__ = "data_dictionary_tables"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    source_version: Mapped[str] = mapped_column(String(64), index=True)
    table_id: Mapped[str] = mapped_column(String(64), index=True)
    module_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    table_name: Mapped[str] = mapped_column(String(255), index=True)
    physical_table: Mapped[str] = mapped_column(String(255), index=True)
    data_types_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    semantics_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    user_questions_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    source_path: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(32), default="published", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "ix_dictionary_tables_version_table_id",
            "source_version",
            "table_id",
        ),
    )


class DataDictionaryField(Base):
    __tablename__ = "data_dictionary_fields"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    table_ref: Mapped[str] = mapped_column(
        String(96), ForeignKey("data_dictionary_tables.id"), index=True
    )
    field_name: Mapped[str] = mapped_column(String(255))
    physical_field: Mapped[str] = mapped_column(String(255), index=True)
    semantic: Mapped[str] = mapped_column(Text, default="")
    aliases_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    data_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    queryable: Mapped[bool] = mapped_column(Boolean, default=True)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        # Legacy company dictionaries can repeat the same physical field in a
        # table (for example, repeated geology structure records).  Keep a
        # lookup index but do not reject those source rows during import.
        Index("ix_dictionary_fields_table_physical", "table_ref", "physical_field"),
    )


class DataDictionaryQuestion(Base):
    __tablename__ = "data_dictionary_questions"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    table_ref: Mapped[str] = mapped_column(
        String(96), ForeignKey("data_dictionary_tables.id"), index=True
    )
    question: Mapped[str] = mapped_column(Text)
    query_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    example_plan_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SpatialRegion(Base):
    """Region name index used by natural-language spatial queries.

    ``geometry`` is stored as GeoJSON/WKT text in the portable model.  A
    PostGIS deployment can promote it to a native geometry column without
    changing the API contract; ``embedding`` follows the same migration path
    to pgvector when the production embedding dimension is fixed.
    """

    __tablename__ = "spatial_region"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    name_short: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    region_type: Mapped[str] = mapped_column(String(64), index=True)
    region_type_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_table: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    region_code: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    geometry: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedding: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_spatial_region_name_type", "name", "region_type"),
        Index("ix_spatial_region_short_name_type", "name_short", "region_type"),
    )


class SpatialRegionAlias(Base):
    __tablename__ = "spatial_region_aliases"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    region_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("spatial_region.id"), index=True
    )
    alias: Mapped[str] = mapped_column(String(255), index=True)
    alias_type: Mapped[str] = mapped_column(String(64), default="manual")
    confidence: Mapped[float] = mapped_column(default=1.0)
    source: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(32), default="published", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_spatial_region_alias_region_alias", "region_id", "alias", unique=True),
    )


class SpatialRegionRelation(Base):
    __tablename__ = "spatial_region_relations"
    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    parent_region_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("spatial_region.id"), index=True
    )
    child_region_id: Mapped[str] = mapped_column(
        String(96), ForeignKey("spatial_region.id"), index=True
    )
    relation_type: Mapped[str] = mapped_column(String(64), default="contains")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "ix_spatial_region_relation_parent_child_type",
            "parent_region_id",
            "child_region_id",
            "relation_type",
            unique=True,
        ),
    )


class QueryResultRecord(Base):
    __tablename__ = "query_results"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(64), index=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True)
    data_source_id: Mapped[str] = mapped_column(String(64))
    query_type: Mapped[str] = mapped_column(String(32))
    query_plan_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    schema_version: Mapped[str] = mapped_column(String(64))
    safe_sql_hash: Mapped[str] = mapped_column(String(64))
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    geometry_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    srid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bbox_json: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="completed", index=True)
    rows_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
