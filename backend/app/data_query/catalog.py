from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.models import DataSource, SchemaRegistryEntry
from app.db.session import build_engine

_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

TABLE_ALIASES: dict[str, list[str]] = {
    "deposits": ["矿床", "矿点", "矿产地", "deposit"],
    "faults": ["断层", "断裂", "fault"],
    "geochem_samples": ["化探点", "化探样品", "异常点", "geochem", "geochemistry"],
    "admin_regions": ["行政区", "行政区域", "admin region"],
    "prediction_zones": [
        "预测区",
        "成矿预测区",
        "成矿概率",
        "概率",
        "概率区域",
        "高概率区",
        "prediction zone",
    ],
    "hongya_hazard_points": [
        "地质灾害",
        "灾害隐患点",
        "隐患点",
        "滑坡",
        "崩塌",
        "泥石流",
        "hazard points",
    ],
    "hongya_earthquakes": ["地震", "地震目录", "earthquake", "earthquakes"],
    "hongya_osm_roads": ["道路", "公路", "道路辅助", "roads", "road"],
    "hongya_osm_waterways": ["水系", "河流", "河道", "水系辅助", "waterways"],
    "hongya_admin_boundary_members": ["行政边界", "洪雅县边界", "边界", "admin boundary"],
    "hongya_dem_inventory": [
        "dem",
        "高程",
        "坡度",
        "坡向",
        "地形起伏",
        "地形分析",
        "栅格",
    ],
    "zhaoyuan_gold_deposits": ["金矿", "金矿点", "找矿", "矿床", "gold deposits"],
    "zhaoyuan_active_faults": ["断层", "断裂", "构造", "活动断层", "fault", "structure"],
    "zhaoyuan_osm_roads": ["道路", "公路", "道路辅助", "roads", "road"],
    "zhaoyuan_osm_waterways": ["水系", "河流", "河道", "水系辅助", "waterways"],
    "zhaoyuan_admin_boundary": ["行政区", "行政边界", "招远市边界", "边界", "admin boundary"],
    "zhaoyuan_dem_inventory": ["dem", "高程", "坡度", "坡向", "地形起伏", "地形分析", "栅格"],
}

COLUMN_ALIASES: dict[tuple[str, str], list[str]] = {
    ("deposits", "mineral_type"): ["矿种", "矿物类型", "mineral", "gold", "copper"],
    ("deposits", "deposit_type"): ["矿床类型", "矿床成因类型", "deposit type"],
    ("deposits", "scale"): ["规模", "矿床规模", "scale"],
    ("faults", "fault_type"): ["断层类型", "断裂类型", "fault type"],
    ("faults", "length_km"): ["长度", "长度公里", "length"],
    ("geochem_samples", "au_ppb"): ["Au", "金", "gold", "金含量", "金异常"],
    ("geochem_samples", "ag_ppm"): ["Ag", "银", "silver"],
    ("geochem_samples", "cu_ppm"): ["Cu", "铜", "copper"],
    ("admin_regions", "name"): ["行政区名称", "区域名称", "region"],
    ("prediction_zones", "probability"): ["概率", "成矿概率", "probability"],
    ("hongya_hazard_points", "hazard_type"): ["灾害类型", "隐患类型", "类型"],
    ("hongya_hazard_points", "danger_level"): ["危险等级", "险情等级", "风险等级"],
    ("hongya_hazard_points", "threatened_people"): ["受威胁人数", "威胁人数", "人数"],
    ("hongya_hazard_points", "threatened_households"): ["受威胁户数", "威胁户数", "户数"],
    ("hongya_hazard_points", "threatened_property_wan"): ["受威胁财产", "财产损失", "万元"],
    ("hongya_hazard_points", "trigger_factor"): ["诱发因素", "触发因素"],
    ("hongya_hazard_points", "township"): ["乡镇", "乡镇名称"],
    ("hongya_earthquakes", "magnitude"): ["震级", "地震强度", "magnitude"],
    ("hongya_earthquakes", "depth_km"): ["震源深度", "深度", "depth"],
    ("hongya_earthquakes", "event_time"): ["发震时间", "地震时间", "event time"],
    ("hongya_osm_roads", "highway"): ["道路类型", "公路类型", "highway"],
    ("hongya_osm_waterways", "waterway"): ["水系类型", "河流类型", "waterway"],
    ("hongya_dem_inventory", "layer_name"): ["栅格名称", "地形因子", "layer"],
    ("hongya_dem_inventory", "crs"): ["坐标系", "投影", "crs"],
    ("zhaoyuan_gold_deposits", "site_name"): ["矿点名称", "矿床名称", "名称", "site name"],
    ("zhaoyuan_gold_deposits", "dev_stat"): ["开发状态", "生产状态", "development status"],
    ("zhaoyuan_gold_deposits", "code_list"): ["矿物代码", "矿种代码", "commodity"],
    ("zhaoyuan_gold_deposits", "grade"): ["来源等级", "记录等级", "grade"],
    ("zhaoyuan_active_faults", "fault_name"): ["断层名称", "断裂名称", "fault name"],
    ("zhaoyuan_active_faults", "fault_quality"): ["断层性质", "断裂性质", "fault quality"],
    ("zhaoyuan_active_faults", "active_time"): ["活动时代", "活动时期", "active time"],
    ("zhaoyuan_active_faults", "length_km"): ["长度", "长度公里", "length"],
    ("zhaoyuan_osm_roads", "highway"): ["道路类型", "公路类型", "highway"],
    ("zhaoyuan_osm_waterways", "waterway"): ["水系类型", "河流类型", "waterway"],
    ("zhaoyuan_dem_inventory", "layer_name"): ["栅格名称", "地形因子", "layer"],
    ("zhaoyuan_dem_inventory", "crs"): ["坐标系", "投影", "crs"],
}

COLUMN_UNITS: dict[tuple[str, str], str] = {
    ("geochem_samples", "au_ppb"): "ppb",
    ("geochem_samples", "ag_ppm"): "ppm",
    ("geochem_samples", "cu_ppm"): "ppm",
    ("faults", "length_km"): "km",
    ("prediction_zones", "probability"): "ratio",
    ("hongya_hazard_points", "threatened_property_wan"): "万元",
    ("hongya_earthquakes", "depth_km"): "km",
    ("hongya_earthquakes", "magnitude"): "级",
}


def _now() -> datetime:
    return datetime.now(UTC)


def _quote_identifier(value: str) -> str:
    if not _SAFE_IDENTIFIER.fullmatch(value):
        raise ValueError(f"unsafe database identifier: {value}")
    return f'"{value}"'


def _entry_id(data_source_id: str, schema_name: str, table_name: str, column_name: str) -> str:
    raw = f"{data_source_id}:{schema_name}:{table_name}:{column_name}".encode()
    return f"schema_{hashlib.sha256(raw).hexdigest()[:32]}"


class DataSourceCatalog:
    def __init__(
        self, database_url: str | None = None, settings: Settings | None = None
    ) -> None:
        self.settings = settings or get_settings()
        engine = build_engine(database_url or self.settings.stage4_database_url)
        self.session_factory = sessionmaker(
            bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    @staticmethod
    def _read(row: DataSource) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "type": row.source_type,
            "status": row.status,
            "read_only": row.read_only,
            "project_scope": list(row.project_scope_json or []),
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    def upsert(
        self,
        *,
        source_id: str,
        name: str,
        connection_ref: str,
        project_scope: list[str],
        source_type: str = "postgresql_postgis",
        read_only: bool = True,
    ) -> dict[str, Any]:
        now = _now()
        with self.session_factory() as session:
            row = session.get(DataSource, source_id)
            if row is None:
                row = DataSource(id=source_id, created_at=now)
                session.add(row)
            row.name = name
            row.source_type = source_type
            row.connection_ref = connection_ref
            row.status = "active"
            row.read_only = read_only
            row.project_scope_json = project_scope
            row.updated_at = now
            session.commit()
            return self._read(row)

    def list(self) -> list[dict[str, Any]]:
        with self.session_factory() as session:
            rows = session.scalars(select(DataSource).order_by(DataSource.name)).all()
            return [self._read(row) for row in rows]

    def get(self, source_id: str) -> DataSource | None:
        with self.session_factory() as session:
            row = session.get(DataSource, source_id)
            if row is None:
                return None
            session.expunge(row)
            return row

    def connection_url(self, source_id: str) -> str:
        with self.session_factory() as session:
            row = session.get(DataSource, source_id)
            if row is None:
                raise KeyError(f"data source not found: {source_id}")
            if row.connection_ref in {
                "stage4-local",
                "stage4_postgres",
                "stage75_postgis",
                "hongya-postgis-local",
                "zhaoyuan-gold-postgis-local",
            }:
                return self.settings.stage4_database_url
            raise ValueError("data source connection_ref is not configured")


class SchemaRegistry:
    def __init__(
        self, database_url: str | None = None, settings: Settings | None = None
    ) -> None:
        self.settings = settings or get_settings()
        self.database_url = database_url or self.settings.stage4_database_url
        engine = build_engine(self.database_url)
        self.session_factory = sessionmaker(
            bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
        )

    @staticmethod
    def _column_read(row: SchemaRegistryEntry) -> dict[str, Any]:
        return {
            "column": row.column_name,
            "data_type": row.data_type,
            "nullable": row.nullable,
            "primary_key": row.primary_key,
            "comment": row.comment,
            "semantic_aliases": list(row.semantic_aliases_json or []),
            "unit": row.unit,
            "domain": dict(row.domain_json or {}),
            "queryable": row.queryable,
            "sensitive": row.sensitive,
            "geometry_column": row.geometry_column,
            "geometry_type": row.geometry_type,
            "srid": row.srid,
            "coordinate_dimension": row.coordinate_dimension,
            "spatial_index": row.spatial_index,
            "extent": row.extent_json,
            "feature_count_estimate": row.feature_count_estimate,
        }

    def list_entries(self, data_source_id: str) -> list[SchemaRegistryEntry]:
        with self.session_factory() as session:
            rows = session.scalars(
                select(SchemaRegistryEntry)
                .where(SchemaRegistryEntry.data_source_id == data_source_id)
                .order_by(
                    SchemaRegistryEntry.schema_name,
                    SchemaRegistryEntry.table_name,
                    SchemaRegistryEntry.id,
                )
            ).all()
            for row in rows:
                session.expunge(row)
            return rows

    def grouped(self, data_source_id: str) -> dict[str, Any]:
        entries = self.list_entries(data_source_id)
        tables: dict[tuple[str, str], dict[str, Any]] = {}
        for row in entries:
            key = (row.schema_name, row.table_name)
            table = tables.setdefault(
                key,
                {
                    "schema": row.schema_name,
                    "table": row.table_name,
                    "project_ids": [],
                    "aliases": TABLE_ALIASES.get(row.table_name, []),
                    "columns": [],
                },
            )
            if row.project_id and row.project_id not in table["project_ids"]:
                table["project_ids"].append(row.project_id)
            table["columns"].append(self._column_read(row))
        refreshed_at = max((row.refreshed_at for row in entries if row.refreshed_at), default=None)
        versions = {row.schema_version for row in entries}
        return {
            "data_source_id": data_source_id,
            "schema_version": sorted(versions)[-1] if versions else "v1",
            "refreshed_at": refreshed_at,
            "tables": list(tables.values()),
        }

    def refresh(
        self,
        data_source_id: str,
        *,
        mode: str = "full",
        schema_name: str | None = None,
    ) -> dict[str, Any]:
        catalog = DataSourceCatalog(self.database_url, settings=self.settings)
        source = catalog.get(data_source_id)
        if source is None:
            raise KeyError(f"data source not found: {data_source_id}")
        source_schema = schema_name or self.settings.stage4_schema_name
        _quote_identifier(source_schema)
        target_engine = build_engine(catalog.connection_url(data_source_id))
        with target_engine.connect() as connection:
            physical_tables = connection.execute(
                text(
                    """
                    select table_name
                    from information_schema.tables
                    where table_schema = :schema_name and table_type = 'BASE TABLE'
                    order by table_name
                    """
                ),
                {"schema_name": source_schema},
            ).scalars().all()
            tables = [
                table_name
                for table_name in physical_tables
                if self._table_allowed_for_source(data_source_id, table_name)
            ]
            allowed_tables = set(tables)
            columns = connection.execute(
                text(
                    """
                    select table_name, column_name, data_type, is_nullable, ordinal_position
                    from information_schema.columns
                    where table_schema = :schema_name
                    order by table_name, ordinal_position
                    """
                ),
                {"schema_name": source_schema},
            ).all()
            columns = [row for row in columns if row.table_name in allowed_tables]
            geometry_rows = connection.execute(
                text(
                    """
                    select f_table_name, f_geometry_column, type, srid, coord_dimension
                    from public.geometry_columns
                    where f_table_schema = :schema_name
                    """
                ),
                {"schema_name": source_schema},
            ).all()
            indexes = connection.execute(
                text(
                    """
                    select tablename, indexname, indexdef
                    from pg_indexes
                    where schemaname = :schema_name
                    """
                ),
                {"schema_name": source_schema},
            ).all()
            primary_keys = connection.execute(
                text(
                    """
                    select table_name, column_name
                    from information_schema.key_column_usage
                    where table_schema = :schema_name
                      and constraint_name in (
                        select constraint_name
                        from information_schema.table_constraints
                        where table_schema = :schema_name and constraint_type = 'PRIMARY KEY'
                      )
                    """
                ),
                {"schema_name": source_schema},
            ).all()
            geometry_by_table = {row.f_table_name: row for row in geometry_rows}
            primary_key_set = {(row.table_name, row.column_name) for row in primary_keys}
            spatial_index_tables = {
                row.tablename
                for row in indexes
                if "using gist" in row.indexdef.lower()
            }
            count_by_table: dict[str, int] = {}
            extent_by_table: dict[str, list[float] | None] = {}
            for table_name in tables:
                quoted_table = _quote_identifier(table_name)
                count_by_table[table_name] = int(
                    connection.execute(
                        text(
                            f"select count(*) from "
                            f"{_quote_identifier(source_schema)}.{quoted_table}"
                        )
                    ).scalar_one()
                )
                geometry = geometry_by_table.get(table_name)
                extent_by_table[table_name] = None
                if geometry:
                    quoted_column = _quote_identifier(geometry.f_geometry_column)
                    bounds = connection.execute(
                        text(
                            f"select ST_XMin(ST_Extent({quoted_column})), "
                            f"ST_YMin(ST_Extent({quoted_column})), "
                            f"ST_XMax(ST_Extent({quoted_column})), "
                            f"ST_YMax(ST_Extent({quoted_column})) "
                            f"from {_quote_identifier(source_schema)}.{quoted_table}"
                        )
                    ).one()
                    if bounds[0] is not None:
                        extent_by_table[table_name] = [float(value) for value in bounds]
        now = _now()
        version = now.strftime("v%Y%m%d%H%M%S")
        with self.session_factory() as session:
            if mode == "full":
                session.execute(
                    delete(SchemaRegistryEntry).where(
                        SchemaRegistryEntry.data_source_id == data_source_id
                    )
                )
            for row in columns:
                geometry = geometry_by_table.get(row.table_name)
                is_geometry_column = bool(
                    geometry and row.column_name == geometry.f_geometry_column
                )
                aliases = COLUMN_ALIASES.get((row.table_name, row.column_name), [])
                if is_geometry_column:
                    aliases = ["空间几何", "geometry", "位置"]
                entry = SchemaRegistryEntry(
                    id=_entry_id(data_source_id, source_schema, row.table_name, row.column_name),
                    data_source_id=data_source_id,
                    schema_name=source_schema,
                    table_name=row.table_name,
                    column_name=row.column_name,
                    data_type=row.data_type,
                    nullable=row.is_nullable == "YES",
                    primary_key=(row.table_name, row.column_name) in primary_key_set,
                    semantic_aliases_json=aliases,
                    unit=COLUMN_UNITS.get((row.table_name, row.column_name)),
                    project_id=None,
                    queryable=row.column_name != "project_id",
                    sensitive=self._is_sensitive_column(
                        data_source_id,
                        source_schema,
                        row.table_name,
                        row.column_name,
                    ),
                    geometry_column=geometry.f_geometry_column if is_geometry_column else None,
                    geometry_type=geometry.type if is_geometry_column else None,
                    srid=geometry.srid if is_geometry_column else None,
                    coordinate_dimension=geometry.coord_dimension if is_geometry_column else None,
                    spatial_index=is_geometry_column and row.table_name in spatial_index_tables,
                    extent_json=extent_by_table[row.table_name],
                    feature_count_estimate=count_by_table[row.table_name],
                    schema_version=version,
                    refreshed_at=now,
                    created_at=now,
                    updated_at=now,
                )
                session.merge(entry)
            session.commit()
        return {
            "data_source_id": data_source_id,
            "mode": mode,
            "schema_version": version,
            "table_count": len(tables),
            "column_count": len(columns),
            "refreshed_at": now,
        }

    def _is_sensitive_column(
        self,
        data_source_id: str,
        schema_name: str,
        table_name: str,
        column_name: str,
    ) -> bool:
        """Resolve sensitivity from explicit deployment metadata.

        Database introspection cannot reliably infer business sensitivity.  A
        deployment therefore supplies exact identifiers using
        ``DATA_QUERY_SENSITIVE_COLUMNS``.  Both ``table.column`` and
        ``schema.table.column`` forms are accepted, while a bare column name
        applies across governed sources and should be used sparingly.
        """

        configured = {
            str(value).strip().lower()
            for value in self.settings.data_query_sensitive_columns
            if str(value).strip()
        }
        candidates = {
            column_name.lower(),
            f"{table_name}.{column_name}".lower(),
            f"{schema_name}.{table_name}.{column_name}".lower(),
            f"{data_source_id}:{schema_name}.{table_name}.{column_name}".lower(),
        }
        return bool(configured.intersection(candidates))

    @staticmethod
    def _table_allowed_for_source(data_source_id: str, table_name: str) -> bool:
        """Keep project-scoped scenario tables out of unrelated catalogs.

        All scenarios currently share the physical Stage 4 PostGIS schema, but
        their governed data sources are separate.  The catalog must not let a
        new project's table name change query planning for an existing project.
        """

        if data_source_id == "source_zhaoyuan_gold_postgis":
            return table_name.startswith("zhaoyuan_")
        if data_source_id == "source_hongya_postgis":
            return table_name.startswith("hongya_")
        if data_source_id == "stage4-postgis-local":
            return not table_name.startswith(("hongya_", "zhaoyuan_", "stage75_"))
        return True


data_source_catalog = DataSourceCatalog()
schema_registry = SchemaRegistry()
