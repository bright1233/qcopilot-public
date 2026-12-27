# ruff: noqa: E402, E501

"""Import the real Zhaoyuan gold-targeting scenario into PostGIS and governance.

The importer is idempotent.  It creates only scenario-prefixed tables, keeps
the source files in managed asset storage, and registers server-side layer
bindings consumed by the existing layer API.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import psycopg
import rasterio
from psycopg.types.json import Jsonb
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.models import DataAsset, DataSource, Layer, Project, ProjectMember
from app.services.data_asset_storage import DataAssetStorage

PROJECT_ID = "project_zhaoyuan_gold_targeting"
SOURCE_ID = "source_zhaoyuan_gold_postgis"
CONNECTION_REF = "zhaoyuan-gold-postgis-local"
SCENARIO_ID = "shandong_zhaoyuan_gold_targeting"
SCHEMA = "qcopilot_stage4"
ROOT = Path(__file__).resolve().parents[2] / "data" / SCENARIO_ID
# Runtime serves all registered assets from the configured managed root.  A
# scenario-local default is retained for standalone imports, but production
# imports must use the same root as the API; otherwise the DB metadata points
# at files the download endpoint cannot see.
MANAGED_ROOT = Path(os.getenv("QCOPILOT_DATA_ASSET_ROOT") or ROOT / "managed_assets")
_SAFE_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _url(value: str) -> str:
    return value.replace("postgresql+psycopg://", "postgresql://", 1)


def _sqlalchemy_url(value: str) -> str:
    return value.replace("postgresql://", "postgresql+psycopg://", 1)


def _admin_url(name: str, default: str) -> str:
    return _url(os.getenv(name, default))


def _now() -> datetime:
    return datetime.now(UTC)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _size_label(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}"
    return f"{size} B"


def _quote(identifier: str) -> str:
    if not _SAFE_IDENT.fullmatch(identifier):
        raise ValueError(f"unsafe identifier: {identifier}")
    return f'"{identifier}"'


def _load_features(path: Path) -> list[dict[str, Any]]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("type") != "FeatureCollection":
        raise ValueError(f"not a GeoJSON FeatureCollection: {path}")
    return list(document.get("features", []))


def _raster_statistics(path: Path) -> dict[str, Any]:
    with rasterio.open(path) as dataset:
        stats = dataset.stats()[0]
        return {
            "crs": str(dataset.crs) if dataset.crs else None,
            "width": dataset.width,
            "height": dataset.height,
            "band": 1,
            "dtype": dataset.dtypes[0],
            "nodata": dataset.nodata,
            "pixel_size": [dataset.transform.a, abs(dataset.transform.e)],
            "bounds": [dataset.bounds.left, dataset.bounds.bottom, dataset.bounds.right, dataset.bounds.top],
            "min": stats.min,
            "max": stats.max,
            "mean": stats.mean,
            "std": stats.std,
        }


def _create_tables(cur: psycopg.Cursor[Any]) -> None:
    schema = _quote(SCHEMA)
    cur.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    cur.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    cur.execute("CREATE EXTENSION IF NOT EXISTS postgis_raster")
    cur.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {schema}.zhaoyuan_gold_deposits (
            id text PRIMARY KEY,
            project_id text NOT NULL,
            dep_id text,
            site_name text,
            dev_stat text,
            code_list text,
            grade text,
            longitude double precision NOT NULL,
            latitude double precision NOT NULL,
            geom geometry(Point, 4326) NOT NULL
        )
        """
    )
    for table, columns in (
        ("zhaoyuan_osm_roads", "name text, highway text, osm_id bigint, tags jsonb, geom geometry(Geometry, 4326)"),
        ("zhaoyuan_osm_waterways", "name text, waterway text, osm_id bigint, tags jsonb, geom geometry(Geometry, 4326)"),
        ("zhaoyuan_admin_boundary", "name text, osm_ref bigint, tags jsonb, geom geometry(Geometry, 4326)"),
    ):
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {schema}.{_quote(table)} (
                id text PRIMARY KEY,
                project_id text NOT NULL,
                {columns}
            )
            """
        )
    cur.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {schema}.zhaoyuan_active_faults (
            id text PRIMARY KEY,
            project_id text NOT NULL,
            source_id text NOT NULL,
            shap_id text,
            object_id text,
            fault_name text,
            fault_quality text,
            fracture_quality text,
            active_time text,
            latest_active text,
            active_basis text,
            trend text,
            fault_type text,
            source_shape_length double precision,
            segment_index integer,
            part_index integer,
            length_km double precision NOT NULL,
            geom geometry(LineString, 4326) NOT NULL
        )
        """
    )
    cur.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {schema}.zhaoyuan_dem_inventory (
            id text PRIMARY KEY,
            project_id text NOT NULL,
            layer_name text NOT NULL,
            source_file text NOT NULL,
            storage_uri text NOT NULL,
            crs text NOT NULL,
            width integer NOT NULL,
            height integer NOT NULL,
            dtype text NOT NULL,
            nodata double precision,
            sha256 text NOT NULL,
            metadata jsonb NOT NULL DEFAULT '{{}}'::jsonb
        )
        """
    )
    all_tables = (
        "zhaoyuan_gold_deposits",
        "zhaoyuan_osm_roads",
        "zhaoyuan_osm_waterways",
        "zhaoyuan_admin_boundary",
        "zhaoyuan_active_faults",
        "zhaoyuan_dem_inventory",
    )
    for table in all_tables:
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS {_quote(table + '_project_idx')} "
            f"ON {schema}.{_quote(table)} (project_id)"
        )
    for table in all_tables[:4]:
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS {_quote(table + '_geom_idx')} "
            f"ON {schema}.{_quote(table)} USING GIST (geom)"
        )


def _import_gold(cur: psycopg.Cursor[Any]) -> int:
    features = _load_features(ROOT / "processed" / "deposits" / "zhaoyuan_gold_deposits.geojson")
    schema = _quote(SCHEMA)
    cur.execute(f"DELETE FROM {schema}.zhaoyuan_gold_deposits WHERE project_id = %s", (PROJECT_ID,))
    sql = f"""
        INSERT INTO {schema}.zhaoyuan_gold_deposits
            (id, project_id, dep_id, site_name, dev_stat, code_list, grade,
             longitude, latitude, geom)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s,
                ST_SetSRID(ST_Point(%s, %s), 4326))
        ON CONFLICT (id) DO UPDATE SET
            project_id=EXCLUDED.project_id, dep_id=EXCLUDED.dep_id,
            site_name=EXCLUDED.site_name, dev_stat=EXCLUDED.dev_stat,
            code_list=EXCLUDED.code_list, grade=EXCLUDED.grade,
            longitude=EXCLUDED.longitude, latitude=EXCLUDED.latitude,
            geom=EXCLUDED.geom
    """
    values = []
    for index, feature in enumerate(features):
        properties = dict(feature.get("properties") or {})
        coordinates = (feature.get("geometry") or {}).get("coordinates") or [None, None]
        if coordinates[0] is None or coordinates[1] is None:
            continue
        dep_id = str(properties.get("dep_id") or f"row_{index}")
        values.append(
            (
                f"zhaoyuan_gold_{dep_id}",
                PROJECT_ID,
                dep_id,
                properties.get("site_name"),
                properties.get("dev_stat"),
                properties.get("code_list"),
                properties.get("grade"),
                float(coordinates[0]),
                float(coordinates[1]),
                float(coordinates[0]),
                float(coordinates[1]),
            )
        )
    cur.execute(
        f"CREATE INDEX IF NOT EXISTS zhaoyuan_active_faults_geom_idx "
        f"ON {schema}.zhaoyuan_active_faults USING GIST (geom)"
    )
    cur.executemany(sql, values)
    return len(values)


def _import_context(cur: psycopg.Cursor[Any], filename: str, table: str) -> int:
    features = _load_features(ROOT / "processed" / "context" / filename)
    schema = _quote(SCHEMA)
    cur.execute(f"DELETE FROM {schema}.{_quote(table)} WHERE project_id = %s", (PROJECT_ID,))
    if table == "zhaoyuan_osm_roads":
        sql = f"""
            INSERT INTO {schema}.{_quote(table)} (id, project_id, name, highway, osm_id, tags, geom)
            VALUES (%s, %s, %s, %s, %s, %s, ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))
            ON CONFLICT (id) DO UPDATE SET project_id=EXCLUDED.project_id,
                name=EXCLUDED.name, highway=EXCLUDED.highway, osm_id=EXCLUDED.osm_id,
                tags=EXCLUDED.tags, geom=EXCLUDED.geom
        """
        field = "highway"
    elif table == "zhaoyuan_osm_waterways":
        sql = f"""
            INSERT INTO {schema}.{_quote(table)} (id, project_id, name, waterway, osm_id, tags, geom)
            VALUES (%s, %s, %s, %s, %s, %s, ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))
            ON CONFLICT (id) DO UPDATE SET project_id=EXCLUDED.project_id,
                name=EXCLUDED.name, waterway=EXCLUDED.waterway, osm_id=EXCLUDED.osm_id,
                tags=EXCLUDED.tags, geom=EXCLUDED.geom
        """
        field = "waterway"
    else:
        sql = f"""
            INSERT INTO {schema}.{_quote(table)} (id, project_id, name, osm_ref, tags, geom)
            VALUES (%s, %s, %s, %s, %s, ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))
            ON CONFLICT (id) DO UPDATE SET project_id=EXCLUDED.project_id,
                name=EXCLUDED.name, osm_ref=EXCLUDED.osm_ref,
                tags=EXCLUDED.tags, geom=EXCLUDED.geom
        """
        field = "boundary"
    values = []
    for index, feature in enumerate(features):
        properties = dict(feature.get("properties") or {})
        geometry = feature.get("geometry")
        if not geometry:
            continue
        osm_id = properties.get("osm_id") or properties.get("osm_id")
        if table == "zhaoyuan_admin_boundary":
            values.append(
                (
                    f"zhaoyuan_{field}_{index:06d}",
                    PROJECT_ID,
                    properties.get("name"),
                    int(osm_id) if osm_id is not None and str(osm_id).isdigit() else None,
                    Jsonb(properties),
                    _json(geometry),
                )
            )
        else:
            values.append(
                (
                    f"zhaoyuan_{field}_{index:06d}",
                    PROJECT_ID,
                    properties.get("name"),
                    properties.get(field),
                    int(osm_id) if osm_id is not None and str(osm_id).isdigit() else None,
                    Jsonb(properties),
                    _json(geometry),
                )
            )
    cur.executemany(sql, values)
    return len(values)


def _import_faults(cur: psycopg.Cursor[Any]) -> int:
    features = _load_features(ROOT / "processed" / "context" / "zhaoyuan_active_faults.geojson")
    schema = _quote(SCHEMA)
    cur.execute(f"DELETE FROM {schema}.zhaoyuan_active_faults WHERE project_id = %s", (PROJECT_ID,))
    sql = f"""
        INSERT INTO {schema}.zhaoyuan_active_faults
            (id, project_id, source_id, shap_id, object_id, fault_name,
             fault_quality, fracture_quality, active_time, latest_active,
             active_basis, trend, fault_type, source_shape_length,
             segment_index, part_index, length_km, geom)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s,
                ST_Length(ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326), 32651)) / 1000.0,
                ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))
        ON CONFLICT (id) DO UPDATE SET
            project_id=EXCLUDED.project_id, source_id=EXCLUDED.source_id,
            shap_id=EXCLUDED.shap_id, object_id=EXCLUDED.object_id,
            fault_name=EXCLUDED.fault_name, fault_quality=EXCLUDED.fault_quality,
            fracture_quality=EXCLUDED.fracture_quality,
            active_time=EXCLUDED.active_time, latest_active=EXCLUDED.latest_active,
            active_basis=EXCLUDED.active_basis, trend=EXCLUDED.trend,
            fault_type=EXCLUDED.fault_type,
            source_shape_length=EXCLUDED.source_shape_length,
            segment_index=EXCLUDED.segment_index, part_index=EXCLUDED.part_index,
            length_km=EXCLUDED.length_km, geom=EXCLUDED.geom
    """
    values = []
    for index, feature in enumerate(features):
        properties = dict(feature.get("properties") or {})
        geometry = feature.get("geometry")
        if not geometry or geometry.get("type") != "LineString":
            continue
        values.append(
            (
                f"zhaoyuan_fault_{index:06d}",
                PROJECT_ID,
                str(properties.get("source_id") or ""),
                properties.get("shap_id"),
                properties.get("object_id"),
                properties.get("fault_name"),
                properties.get("fault_quality"),
                properties.get("fracture_quality"),
                properties.get("active_time"),
                properties.get("latest_active"),
                properties.get("active_basis"),
                properties.get("trend"),
                properties.get("fault_type"),
                properties.get("source_shape_length"),
                properties.get("segment_index"),
                properties.get("part_index"),
                _json(geometry),
                _json(geometry),
            )
        )
    cur.executemany(sql, values)
    return len(values)


def _import_dem_inventory(cur: psycopg.Cursor[Any]) -> int:
    raster_files = (
        ("elevation", "processed/dem/zhaoyuan_elevation_utm51.tif", "data-asset://zhaoyuan_elevation_utm51_tif"),
        ("slope", "processed/dem/zhaoyuan_slope.tif", "data-asset://zhaoyuan_slope_tif"),
        ("aspect", "processed/dem/zhaoyuan_aspect.tif", "data-asset://zhaoyuan_aspect_tif"),
        ("relief_11cell", "processed/dem/zhaoyuan_relief_11cell.tif", "data-asset://zhaoyuan_relief_tif"),
    )
    schema = _quote(SCHEMA)
    cur.execute(f"DELETE FROM {schema}.zhaoyuan_dem_inventory WHERE project_id = %s", (PROJECT_ID,))
    for layer_name, relative, storage_uri in raster_files:
        path = ROOT / relative
        content = path.read_bytes()
        with rasterio.open(path) as dataset:
            metadata = {
                "transform": list(dataset.transform)[:6],
                "bounds": [float(value) for value in dataset.bounds],
                "count": dataset.count,
                "resolution": [float(value) for value in dataset.res],
            }
            values = (
                f"zhaoyuan_dem_{layer_name}", PROJECT_ID, layer_name, relative,
                storage_uri, str(dataset.crs), dataset.width, dataset.height,
                dataset.dtypes[0], dataset.nodata, _sha256(content), Jsonb(metadata),
            )
        cur.execute(
            f"""
            INSERT INTO {schema}.zhaoyuan_dem_inventory
                (id, project_id, layer_name, source_file, storage_uri, crs, width,
                 height, dtype, nodata, sha256, metadata)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET project_id=EXCLUDED.project_id,
                layer_name=EXCLUDED.layer_name, source_file=EXCLUDED.source_file,
                storage_uri=EXCLUDED.storage_uri, crs=EXCLUDED.crs,
                width=EXCLUDED.width, height=EXCLUDED.height, dtype=EXCLUDED.dtype,
                nodata=EXCLUDED.nodata, sha256=EXCLUDED.sha256, metadata=EXCLUDED.metadata
            """,
            values,
        )
    return len(raster_files)


def _import_postgis(data_url: str) -> dict[str, Any]:
    with psycopg.connect(data_url) as conn:
        with conn.cursor() as cur:
            _create_tables(cur)
            read_role = os.getenv("QCOPILOT_DATA_QUERY_ROLE", "qcopilot")
            schema = _quote(SCHEMA)
            cur.execute(f"GRANT USAGE ON SCHEMA {schema} TO {_quote(read_role)}")
            cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {_quote(read_role)}")
            cur.execute(f"GRANT SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO {_quote(read_role)}")
            counts = {
                "gold_deposits": _import_gold(cur),
                "roads": _import_context(cur, "zhaoyuan_major_roads.geojson", "zhaoyuan_osm_roads"),
                "waterways": _import_context(cur, "zhaoyuan_waterways.geojson", "zhaoyuan_osm_waterways"),
                "boundary": _import_context(cur, "zhaoyuan_boundary.geojson", "zhaoyuan_admin_boundary"),
                "active_faults": _import_faults(cur),
                "dem_inventory": _import_dem_inventory(cur),
            }
            for table, key in (
                ("zhaoyuan_gold_deposits", "gold_deposits_total"),
                ("zhaoyuan_osm_roads", "roads_total"),
                ("zhaoyuan_osm_waterways", "waterways_total"),
                ("zhaoyuan_admin_boundary", "boundary_total"),
                ("zhaoyuan_active_faults", "active_faults_total"),
                ("zhaoyuan_dem_inventory", "dem_inventory_total"),
            ):
                counts[key] = int(
                    cur.execute(
                        f"SELECT count(*) FROM {schema}.{table} WHERE project_id = %s", (PROJECT_ID,)
                    ).fetchone()[0]
                )
            counts["area_km2"] = float(
                cur.execute(
                    f"SELECT ST_Area(ST_Transform(geom, 32651)) / 1000000.0 "
                    f"FROM {schema}.zhaoyuan_admin_boundary "
                    "WHERE project_id = %s LIMIT 1",
                    (PROJECT_ID,),
                ).fetchone()[0]
            )
        conn.commit()
    return counts


def _register_source(data_url: str) -> None:
    now = _now()
    with psycopg.connect(data_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO public.data_sources
                    (id, name, source_type, connection_ref, status, read_only,
                     project_scope_json, created_at, updated_at)
                VALUES (%s, %s, 'postgresql_postgis', %s, 'active', true, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name,
                    source_type=EXCLUDED.source_type, connection_ref=EXCLUDED.connection_ref,
                    status=EXCLUDED.status, read_only=EXCLUDED.read_only,
                    project_scope_json=EXCLUDED.project_scope_json, updated_at=EXCLUDED.updated_at
                """,
                (SOURCE_ID, "招远金矿找矿 PostGIS 数据源", CONNECTION_REF, Jsonb([PROJECT_ID]), now, now),
            )
        conn.commit()


def _bbox_from_boundary() -> list[float]:
    document = _load_features(ROOT / "processed" / "context" / "zhaoyuan_boundary.geojson")
    coordinates: list[tuple[float, float]] = []

    def walk(value: Any) -> None:
        if isinstance(value, list) and len(value) == 2 and all(isinstance(item, (int, float)) for item in value):
            coordinates.append((float(value[0]), float(value[1])))
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(document[0]["geometry"]["coordinates"])
    return [min(item[0] for item in coordinates), min(item[1] for item in coordinates), max(item[0] for item in coordinates), max(item[1] for item in coordinates)]


def _register_governance(
    gov_url: str, *, area_km2: float, source_matrix_version: str
) -> dict[str, int]:
    now = _now()
    engine = create_engine(_sqlalchemy_url(gov_url), pool_pre_ping=True)
    bbox = _bbox_from_boundary()
    layers = (
        ("layer_zhaoyuan_gold_deposits", "招远市金矿点", "point", "金矿资源", "Point", "qcopilot_stage4.zhaoyuan_gold_deposits", True, "gold_deposits", None),
        ("layer_zhaoyuan_active_faults", "招远市活动断层", "vector", "构造分析", "LineString", "qcopilot_stage4.zhaoyuan_active_faults", True, "faults", None),
        ("layer_zhaoyuan_roads", "招远市主要道路", "vector", "交通辅助", "LineString", "qcopilot_stage4.zhaoyuan_osm_roads", True, "roads", None),
        ("layer_zhaoyuan_waterways", "招远市水系", "vector", "水系辅助", "LineString", "qcopilot_stage4.zhaoyuan_osm_waterways", True, "waterways", None),
        ("layer_zhaoyuan_boundary", "招远市行政边界", "vector", "行政边界", "Polygon", "qcopilot_stage4.zhaoyuan_admin_boundary", True, "boundary", None),
        ("layer_zhaoyuan_elevation", "招远市 DEM 高程", "raster", "地形分析", "Raster", "qcopilot_stage4.zhaoyuan_dem_inventory", True, None, "zhaoyuan_elevation_utm51_tif"),
        ("layer_zhaoyuan_slope", "招远市坡度", "raster", "地形分析", "Raster", "qcopilot_stage4.zhaoyuan_dem_inventory", False, None, "zhaoyuan_slope_tif"),
        ("layer_zhaoyuan_aspect", "招远市坡向", "raster", "地形分析", "Raster", "qcopilot_stage4.zhaoyuan_dem_inventory", False, None, "zhaoyuan_aspect_tif"),
        ("layer_zhaoyuan_relief", "招远市地形起伏度", "raster", "地形分析", "Raster", "qcopilot_stage4.zhaoyuan_dem_inventory", False, None, "zhaoyuan_relief_tif"),
    )
    assets = (
        ("zhaoyuan_gold_deposits_geojson", "招远市金矿点 GeoJSON", "矢量图层", "processed/deposits/zhaoyuan_gold_deposits.geojson", "EPSG:4326", "USGS MRDS"),
        ("zhaoyuan_gold_deposits_csv", "招远市金矿点 CSV", "文件", "processed/deposits/zhaoyuan_gold_deposits.csv", "EPSG:4326", "USGS MRDS"),
        ("zhaoyuan_boundary_geojson", "招远市行政边界 GeoJSON", "矢量图层", "processed/context/zhaoyuan_boundary.geojson", "EPSG:4326", "Nominatim / OpenStreetMap"),
        ("zhaoyuan_active_faults_geojson", "招远市活动断层 GeoJSON", "矢量图层", "processed/context/zhaoyuan_active_faults.geojson", "EPSG:4326", "山东省防震减灾公共服务平台"),
        ("zhaoyuan_roads_geojson", "招远市主要道路 GeoJSON", "矢量图层", "processed/context/zhaoyuan_major_roads.geojson", "EPSG:4326", "OpenStreetMap / Overpass"),
        ("zhaoyuan_waterways_geojson", "招远市水系 GeoJSON", "矢量图层", "processed/context/zhaoyuan_waterways.geojson", "EPSG:4326", "OpenStreetMap / Overpass"),
        ("zhaoyuan_elevation_utm51_tif", "招远市 DEM 高程", "栅格图层", "processed/dem/zhaoyuan_elevation_utm51.tif", "EPSG:32651", "AWS Terrain Tiles / SRTM"),
        ("zhaoyuan_slope_tif", "招远市坡度栅格", "栅格图层", "processed/dem/zhaoyuan_slope.tif", "EPSG:32651", "由 DEM 派生"),
        ("zhaoyuan_aspect_tif", "招远市坡向栅格", "栅格图层", "processed/dem/zhaoyuan_aspect.tif", "EPSG:32651", "由 DEM 派生"),
        ("zhaoyuan_relief_tif", "招远市地形起伏度栅格", "栅格图层", "processed/dem/zhaoyuan_relief_11cell.tif", "EPSG:32651", "由 DEM 派生"),
        ("zhaoyuan_manifest", "招远金矿场景数据清单", "文件", "metadata/manifest.json", "—", "QCopilot 数据准备记录"),
    )
    with Session(engine) as session, session.begin():
        project = session.get(Project, PROJECT_ID)
        if project is None:
            project = Project(id=PROJECT_ID, name="山东省招远市金矿找矿靶区评价", updated_at=now)
            session.add(project)
        project.name = "山东省招远市金矿找矿靶区评价"
        project.description = "基于招远市金矿点、活动断层、道路、水系、DEM 与地形因子开展找矿靶区初步评价。"
        project.status = "active"
        project.updated_at = now
        project.metadata_json = {
            "type": "金矿找矿靶区评价",
            "color": "#D97706",
            "scenario_id": SCENARIO_ID,
            "location": "山东省烟台市招远市",
            "bbox_wgs84": bbox,
            "area_km2": round(area_km2, 6),
            "source_matrix_version": source_matrix_version,
            "data_source_id": SOURCE_ID,
            "manifest": f"data/{SCENARIO_ID}/metadata/manifest.json",
        }
        member = session.scalar(select(ProjectMember).where(ProjectMember.project_id == PROJECT_ID, ProjectMember.user_id == "user_admin"))
        if member is None:
            session.add(ProjectMember(project_id=PROJECT_ID, user_id="user_admin", role="owner"))
        source = session.get(DataSource, SOURCE_ID)
        if source is None:
            source = DataSource(id=SOURCE_ID, created_at=now)
            session.add(source)
        source.name = "招远金矿找矿 PostGIS 数据源"
        source.source_type = "postgresql_postgis"
        source.connection_ref = CONNECTION_REF
        source.status = "active"
        source.read_only = True
        source.project_scope_json = [PROJECT_ID]
        source.updated_at = now
        for layer_id, name, layer_type, category, geometry_type, table_name, visible, style_key, asset_id in layers:
            layer = session.get(Layer, layer_id)
            if layer is None:
                layer = Layer(id=layer_id, project_id=PROJECT_ID, name=name, layer_type=layer_type)
                session.add(layer)
            layer.project_id = PROJECT_ID
            layer.name = name
            layer.layer_type = layer_type
            layer.visible = visible
            metadata = {
                "category": category,
                "geometry_type": geometry_type,
                "source": "PostGIS",
                "data_source_id": SOURCE_ID,
                "table": table_name,
                "scenario_id": SCENARIO_ID,
                "source_crs": "EPSG:4326" if layer_type != "raster" else "EPSG:32651",
            }
            if style_key:
                metadata.update({"style_key": style_key, "feature_key": style_key})
            if asset_id:
                metadata["asset_id"] = asset_id
            layer.metadata_json = metadata
        storage = DataAssetStorage(MANAGED_ROOT)
        for asset_id, name, asset_type, relative, crs, source_name in assets:
            file_path = ROOT / relative
            content = file_path.read_bytes()
            suffix = file_path.suffix.lower()
            content_type = {
                ".csv": "text/csv",
                ".geojson": "application/geo+json",
                ".tif": "image/tiff",
                ".json": "application/json",
            }.get(suffix, "application/octet-stream")
            stored = storage.put_bytes(content, asset_id=asset_id, filename=file_path.name, content_type=content_type)
            metadata = {
                "crs": crs,
                "tags": ["招远市", "金矿", "找矿评价", "真实数据", source_name],
                "owner": "admin",
                "size": _size_label(len(content)),
                "filename": stored["filename"],
                "content_type": stored["content_type"],
                "size_bytes": len(content),
                "checksum": stored["checksum"],
                "storage_uri": stored["storage_uri"],
                "preview_available": suffix in {".csv", ".geojson", ".json"},
                "scenario_id": SCENARIO_ID,
                "source_file": relative,
            }
            if suffix == ".tif":
                metadata["raster_statistics"] = _raster_statistics(file_path)
            asset = session.get(DataAsset, asset_id)
            if asset is None:
                asset = DataAsset(id=asset_id, name=name, asset_type=asset_type, source=source_name)
                session.add(asset)
            asset.name = name
            asset.asset_type = asset_type
            asset.source = source_name
            asset.project_id = PROJECT_ID
            asset.status = "published"
            asset.metadata_json = metadata
            asset.updated_at = now
    return {"assets": len(assets), "layers": len(layers)}


def run(governance_url: str, data_url: str) -> dict[str, Any]:
    counts = _import_postgis(data_url)
    _register_source(data_url)
    manifest_digest = _sha256((ROOT / "metadata" / "manifest.json").read_bytes())[:16]
    governance_counts = _register_governance(
        governance_url,
        area_km2=float(counts["area_km2"]),
        source_matrix_version=f"manifest:{manifest_digest}",
    )
    return {
        "scenario_id": SCENARIO_ID,
        "project_id": PROJECT_ID,
        "data_source_id": SOURCE_ID,
        "postgis_schema": SCHEMA,
        "postgis_counts": counts,
        "governance_counts": governance_counts,
        "managed_asset_root": str(MANAGED_ROOT),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--governance-url", default=_admin_url("QCOPILOT_GOVERNANCE_ADMIN_URL", "postgresql://postgres@localhost:5432/qcopilot"))
    parser.add_argument("--data-url", default=_admin_url("QCOPILOT_DATA_ADMIN_URL", "postgresql://postgres@localhost:5432/postgres"))
    args = parser.parse_args()
    print(json.dumps(run(args.governance_url, args.data_url), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
