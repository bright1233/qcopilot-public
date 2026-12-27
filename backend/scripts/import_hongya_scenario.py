# ruff: noqa: E402, E501

"""Import the real Hongya geohazard closure dataset into QCopilot.

The importer is intentionally idempotent.  It keeps the existing Stage 4
tables and inserts the scenario into new ``hongya_*`` tables in the same
read-only PostGIS schema.  Source files are copied into managed data-asset
storage and registered in the governance database.
"""

from __future__ import annotations

import argparse
import csv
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

PROJECT_ID = "project_hongya_geohazard"
SOURCE_ID = "source_hongya_postgis"
CONNECTION_REF = "hongya-postgis-local"
SCHEMA = "qcopilot_stage4"
SCENARIO_ID = "sichuan_hongya_geohazard_closure"
ROOT = Path(__file__).resolve().parents[2] / "data" / SCENARIO_ID
# Keep seed/import storage aligned with the API runtime storage root.  The
# scenario-local path remains the safe default for standalone use.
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


def _raster_statistics(path: Path) -> dict[str, Any]:
    """Capture real GeoTIFF display metadata during scenario registration."""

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
            "bounds": [
                dataset.bounds.left,
                dataset.bounds.bottom,
                dataset.bounds.right,
                dataset.bounds.top,
            ],
            "min": stats.min,
            "max": stats.max,
            "mean": stats.mean,
            "std": stats.std,
        }


def _quote(identifier: str) -> str:
    if not _SAFE_IDENT.fullmatch(identifier):
        raise ValueError(f"unsafe identifier: {identifier}")
    return f'"{identifier}"'


def _load_features(path: Path) -> list[dict[str, Any]]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if document.get("type") != "FeatureCollection":
        raise ValueError(f"not a GeoJSON FeatureCollection: {path}")
    return list(document.get("features", []))


def _create_context_tables(cur: psycopg.Cursor[Any]) -> None:
    schema = _quote(SCHEMA)
    cur.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    cur.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    cur.execute("CREATE EXTENSION IF NOT EXISTS postgis_raster")
    cur.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {schema}.hongya_hazard_points (
            id text PRIMARY KEY,
            project_id text NOT NULL,
            hazard_type text NOT NULL,
            county text,
            township text,
            longitude double precision NOT NULL,
            latitude double precision NOT NULL,
            threatened_people integer,
            threatened_households integer,
            threatened_property_wan double precision,
            danger_level text,
            scale_level text,
            trigger_factor text,
            threat_object text,
            discovered_at date,
            aspect_deg double precision,
            volume text,
            source_update_time timestamptz,
            geom geometry(Point, 4326) NOT NULL
        )
        """
    )
    cur.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {schema}.hongya_earthquakes (
            id text PRIMARY KEY,
            project_id text NOT NULL,
            event_time timestamptz,
            longitude double precision NOT NULL,
            latitude double precision NOT NULL,
            depth_km double precision,
            magnitude_type text,
            magnitude double precision,
            epicenter text,
            event_type text,
            geom geometry(Point, 4326) NOT NULL
        )
        """
    )
    for table, columns in (
        (
            "hongya_osm_roads",
            "name text, highway text, osm_id bigint, tags jsonb, geom geometry(Geometry, 4326)",
        ),
        (
            "hongya_osm_waterways",
            "name text, waterway text, osm_id bigint, tags jsonb, geom geometry(Geometry, 4326)",
        ),
        (
            "hongya_admin_boundary_members",
            "role text, osm_ref bigint, tags jsonb, geom geometry(Geometry, 4326)",
        ),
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
        CREATE TABLE IF NOT EXISTS {schema}.hongya_dem_inventory (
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
    for table in (
        "hongya_hazard_points",
        "hongya_earthquakes",
        "hongya_osm_roads",
        "hongya_osm_waterways",
        "hongya_admin_boundary_members",
        "hongya_dem_inventory",
    ):
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS {_quote(table + '_project_idx')} "
            f"ON {schema}.{_quote(table)} (project_id)"
        )
    for table in (
        "hongya_hazard_points",
        "hongya_earthquakes",
        "hongya_osm_roads",
        "hongya_osm_waterways",
        "hongya_admin_boundary_members",
    ):
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS {_quote(table + '_geom_idx')} "
            f"ON {schema}.{_quote(table)} USING GIST (geom)"
        )


def _import_points(cur: psycopg.Cursor[Any]) -> int:
    path = ROOT / "processed" / "hazard_points_sanitized.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig", newline="")))
    schema = _quote(SCHEMA)
    cur.execute(f"DELETE FROM {schema}.hongya_hazard_points WHERE project_id = %s", (PROJECT_ID,))
    sql = f"""
        INSERT INTO {schema}.hongya_hazard_points (
            id, project_id, hazard_type, county, township, longitude, latitude,
            threatened_people, threatened_households, threatened_property_wan,
            danger_level, scale_level, trigger_factor, threat_object, discovered_at,
            aspect_deg, volume, source_update_time, geom
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, ST_SetSRID(ST_Point(%s, %s), 4326)
        )
        ON CONFLICT (id) DO UPDATE SET
            project_id = EXCLUDED.project_id,
            hazard_type = EXCLUDED.hazard_type,
            county = EXCLUDED.county,
            township = EXCLUDED.township,
            longitude = EXCLUDED.longitude,
            latitude = EXCLUDED.latitude,
            threatened_people = EXCLUDED.threatened_people,
            threatened_households = EXCLUDED.threatened_households,
            threatened_property_wan = EXCLUDED.threatened_property_wan,
            danger_level = EXCLUDED.danger_level,
            scale_level = EXCLUDED.scale_level,
            trigger_factor = EXCLUDED.trigger_factor,
            threat_object = EXCLUDED.threat_object,
            discovered_at = EXCLUDED.discovered_at,
            aspect_deg = EXCLUDED.aspect_deg,
            volume = EXCLUDED.volume,
            source_update_time = EXCLUDED.source_update_time,
            geom = EXCLUDED.geom
    """
    values = []
    for row in rows:
        source_update = datetime.fromisoformat(row["source_update_time"].replace(".0", ""))
        values.append(
            (
                row["hazard_id"],
                PROJECT_ID,
                row["hazard_type"],
                row["county"],
                row["township"],
                float(row["longitude"]),
                float(row["latitude"]),
                int(row["threatened_people"] or 0),
                int(row["threatened_households"] or 0),
                float(row["threatened_property_wan"] or 0),
                row["danger_level"],
                row["scale_level"],
                row["trigger_factor"],
                row["threat_object"],
                row["discovered_at"],
                float(row["aspect_deg"] or 0),
                row["volume"],
                source_update,
                float(row["longitude"]),
                float(row["latitude"]),
            )
        )
    cur.executemany(sql, values)
    return len(values)


def _import_earthquakes(cur: psycopg.Cursor[Any]) -> int:
    path = ROOT / "raw" / "earthquakes" / "cenc_hongya_bbox_2009_2026.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig", newline="")))
    schema = _quote(SCHEMA)
    cur.execute(f"DELETE FROM {schema}.hongya_earthquakes WHERE project_id = %s", (PROJECT_ID,))
    sql = f"""
        INSERT INTO {schema}.hongya_earthquakes (
            id, project_id, event_time, longitude, latitude, depth_km,
            magnitude_type, magnitude, epicenter, event_type, geom
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            ST_SetSRID(ST_Point(%s, %s), 4326)
        )
        ON CONFLICT (id) DO UPDATE SET
            project_id = EXCLUDED.project_id,
            event_time = EXCLUDED.event_time,
            longitude = EXCLUDED.longitude,
            latitude = EXCLUDED.latitude,
            depth_km = EXCLUDED.depth_km,
            magnitude_type = EXCLUDED.magnitude_type,
            magnitude = EXCLUDED.magnitude,
            epicenter = EXCLUDED.epicenter,
            event_type = EXCLUDED.event_type,
            geom = EXCLUDED.geom
    """
    values = []
    for row in rows:
        values.append(
            (
                f"cenc_hongya_{row['序号']}",
                PROJECT_ID,
                datetime.strptime(row["发震日期北京时间"], "%Y-%m-%d %H:%M:%S"),
                float(row["经度"]),
                float(row["纬度"]),
                float(row["震源深度Km"]),
                row["震级类型"],
                float(row["震级"]),
                row["震中位置"],
                row["事件类型"],
                float(row["经度"]),
                float(row["纬度"]),
            )
        )
    cur.executemany(sql, values)
    return len(values)


def _import_context(cur: psycopg.Cursor[Any], filename: str, table: str) -> int:
    features = _load_features(ROOT / "processed" / "context" / filename)
    schema = _quote(SCHEMA)
    cur.execute(f"DELETE FROM {schema}.{_quote(table)} WHERE project_id = %s", (PROJECT_ID,))
    if table == "hongya_osm_roads":
        sql = f"""
            INSERT INTO {schema}.{_quote(table)} (id, project_id, name, highway, osm_id, tags, geom)
            VALUES (%s, %s, %s, %s, %s, %s, ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))
            ON CONFLICT (id) DO UPDATE SET project_id=EXCLUDED.project_id,
                name=EXCLUDED.name, highway=EXCLUDED.highway, osm_id=EXCLUDED.osm_id,
                tags=EXCLUDED.tags, geom=EXCLUDED.geom
        """
    elif table == "hongya_osm_waterways":
        sql = f"""
            INSERT INTO {schema}.{_quote(table)} (id, project_id, name, waterway, osm_id, tags, geom)
            VALUES (%s, %s, %s, %s, %s, %s, ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))
            ON CONFLICT (id) DO UPDATE SET project_id=EXCLUDED.project_id,
                name=EXCLUDED.name, waterway=EXCLUDED.waterway, osm_id=EXCLUDED.osm_id,
                tags=EXCLUDED.tags, geom=EXCLUDED.geom
        """
    else:
        sql = f"""
            INSERT INTO {schema}.{_quote(table)} (id, project_id, role, osm_ref, tags, geom)
            VALUES (%s, %s, %s, %s, %s, ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326))
            ON CONFLICT (id) DO UPDATE SET project_id=EXCLUDED.project_id,
                role=EXCLUDED.role, osm_ref=EXCLUDED.osm_ref, tags=EXCLUDED.tags,
                geom=EXCLUDED.geom
        """
    values = []
    for index, feature in enumerate(features):
        props = dict(feature.get("properties") or {})
        geometry = _json(feature["geometry"])
        osm_id = props.get("osm_id")
        if table == "hongya_admin_boundary_members":
            osm_id = props.get("osm_ref")
            values.append(
                (
                    f"hongya_admin_{index:05d}",
                    PROJECT_ID,
                    props.get("role"),
                    osm_id,
                    Jsonb(props),
                    geometry,
                )
            )
        elif table == "hongya_osm_roads":
            values.append(
                (
                    f"hongya_road_{index:06d}",
                    PROJECT_ID,
                    props.get("name"),
                    props.get("highway"),
                    osm_id,
                    Jsonb(props),
                    geometry,
                )
            )
        else:
            values.append(
                (
                    f"hongya_water_{index:06d}",
                    PROJECT_ID,
                    props.get("name"),
                    props.get("waterway"),
                    osm_id,
                    Jsonb(props),
                    geometry,
                )
            )
    cur.executemany(sql, values)
    return len(values)


def _import_dem_inventory(cur: psycopg.Cursor[Any]) -> int:
    raster_files = (
        ("elevation", "processed/dem/elevation_epsg32648.tif"),
        ("slope", "processed/dem/slope_epsg32648.tif"),
        ("aspect", "processed/dem/aspect_epsg32648.tif"),
        ("relief_11cell", "processed/dem/relief_11cell_epsg32648.tif"),
    )
    schema = _quote(SCHEMA)
    cur.execute(f"DELETE FROM {schema}.hongya_dem_inventory WHERE project_id = %s", (PROJECT_ID,))
    for layer_name, relative in raster_files:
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
                f"hongya_dem_{layer_name}", PROJECT_ID, layer_name, relative,
                f"data-asset://hongya_{layer_name}_tif", str(dataset.crs), dataset.width,
                dataset.height, dataset.dtypes[0], dataset.nodata, _sha256(content),
                Jsonb(metadata),
            )
        cur.execute(
            f"""
            INSERT INTO {schema}.hongya_dem_inventory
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


def _import_postgis(data_url: str) -> dict[str, int]:
    with psycopg.connect(data_url) as conn:
        with conn.cursor() as cur:
            _create_context_tables(cur)
            # The importer connects with an administrator so it can create
            # PostGIS objects.  The application/Worker role is read-only and
            # must be granted access explicitly after every idempotent import.
            read_role = os.getenv("QCOPILOT_DATA_QUERY_ROLE", "qcopilot")
            role = _quote(read_role)
            schema = _quote(SCHEMA)
            cur.execute(f"GRANT USAGE ON SCHEMA {schema} TO {role}")
            cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {role}")
            cur.execute(f"GRANT SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO {role}")
            counts = {
                "hazard_points": _import_points(cur),
                "earthquakes": _import_earthquakes(cur),
                "roads": _import_context(cur, "osm_roads.geojson", "hongya_osm_roads"),
                "waterways": _import_context(cur, "osm_waterways.geojson", "hongya_osm_waterways"),
                "boundary_members": _import_context(
                    cur,
                    "osm_hongya_admin_boundary_members.geojson",
                    "hongya_admin_boundary_members",
                ),
                "dem_inventory": _import_dem_inventory(cur),
                "raster_import_blocked": 1,
            }
            counts["postgis_hazard_total"] = cur.execute(
                f"SELECT count(*) FROM {schema}.hongya_hazard_points WHERE project_id = %s",
                (PROJECT_ID,),
            ).fetchone()[0]
            counts["dem_inventory_total"] = cur.execute(
                f"SELECT count(*) FROM {schema}.hongya_dem_inventory WHERE project_id = %s",
                (PROJECT_ID,),
            ).fetchone()[0]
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
                (
                    SOURCE_ID,
                    "洪雅县地质灾害 PostGIS 数据源",
                    CONNECTION_REF,
                    Jsonb([PROJECT_ID]),
                    now,
                    now,
                ),
            )
        conn.commit()


def _register_governance(gov_url: str, data_url: str) -> dict[str, int]:
    now = _now()
    engine = create_engine(_sqlalchemy_url(gov_url), pool_pre_ping=True)
    with Session(engine) as session, session.begin():
        project = session.get(Project, PROJECT_ID)
        if project is None:
            project = Project(id=PROJECT_ID, name="洪雅县地质灾害风险评估", updated_at=now)
            session.add(project)
        project.description = "四川省眉山市洪雅县隐患点风险评估与治理优先级闭环项目"
        project.status = "active"
        project.updated_at = now
        project.metadata_json = {
            "type": "地质灾害风险评估",
            "color": "#2f80ed",
            "scenario_id": SCENARIO_ID,
            "location": "四川省眉山市洪雅县",
            "bbox_wgs84": [102.9413889, 29.5316667, 103.5016667, 29.9888889],
            "data_source_id": SOURCE_ID,
            "manifest": "data/sichuan_hongya_geohazard_closure/metadata/manifest.json",
        }
        member = session.scalar(
            select(ProjectMember).where(
                ProjectMember.project_id == PROJECT_ID,
                ProjectMember.user_id == "user_admin",
            )
        )
        if member is None:
            session.add(ProjectMember(project_id=PROJECT_ID, user_id="user_admin", role="owner"))
        source = session.get(DataSource, SOURCE_ID)
        if source is None:
            source = DataSource(id=SOURCE_ID, created_at=now)
            session.add(source)
        source.name = "洪雅县地质灾害 PostGIS 数据源"
        source.source_type = "postgresql_postgis"
        source.connection_ref = CONNECTION_REF
        source.status = "active"
        source.read_only = True
        source.project_scope_json = [PROJECT_ID]
        source.updated_at = now

        layers = (
            (
                "layer_hongya_hazard_points",
                "洪雅县地质灾害隐患点",
                "point",
                "隐患点",
                "Point",
                "qcopilot_stage4.hongya_hazard_points",
            ),
            (
                "layer_hongya_earthquakes",
                "洪雅县周边地震目录",
                "point",
                "地震辅助",
                "Point",
                "qcopilot_stage4.hongya_earthquakes",
            ),
            (
                "layer_hongya_roads",
                "洪雅县道路辅助数据",
                "vector",
                "交通辅助",
                "LineString",
                "qcopilot_stage4.hongya_osm_roads",
            ),
            (
                "layer_hongya_waterways",
                "洪雅县水系辅助数据",
                "vector",
                "水系辅助",
                "LineString",
                "qcopilot_stage4.hongya_osm_waterways",
            ),
            (
                "layer_hongya_boundary",
                "洪雅县行政边界成员线",
                "vector",
                "行政边界",
                "LineString",
                "qcopilot_stage4.hongya_admin_boundary_members",
            ),
            (
                "layer_hongya_elevation",
                "洪雅县 DEM 高程",
                "raster",
                "地形分析",
                "Raster",
                "qcopilot_stage4.hongya_dem_inventory",
            ),
            (
                "layer_hongya_slope",
                "洪雅县坡度",
                "raster",
                "地形分析",
                "Raster",
                "qcopilot_stage4.hongya_dem_inventory",
            ),
            (
                "layer_hongya_aspect",
                "洪雅县坡向",
                "raster",
                "地形分析",
                "Raster",
                "qcopilot_stage4.hongya_dem_inventory",
            ),
            (
                "layer_hongya_relief",
                "洪雅县地形起伏度",
                "raster",
                "地形分析",
                "Raster",
                "qcopilot_stage4.hongya_dem_inventory",
            ),
        )
        for layer_id, name, layer_type, category, geometry_type, table_name in layers:
            layer = session.get(Layer, layer_id)
            if layer is None:
                layer = Layer(id=layer_id, project_id=PROJECT_ID, name=name, layer_type=layer_type)
                session.add(layer)
            layer.project_id = PROJECT_ID
            layer.name = name
            layer.layer_type = layer_type
            layer.visible = layer_id in {"layer_hongya_hazard_points", "layer_hongya_boundary"}
            layer.metadata_json = {
                "category": category,
                "geometry_type": geometry_type,
                "source": "PostGIS",
                "data_source_id": SOURCE_ID,
                "table": table_name,
                "scenario_id": SCENARIO_ID,
            }
            raster_asset_ids = {
                "layer_hongya_elevation": "hongya_elevation_tif",
                "layer_hongya_slope": "hongya_slope_tif",
                "layer_hongya_aspect": "hongya_aspect_tif",
                "layer_hongya_relief": "hongya_relief_tif",
            }
            if layer_id in raster_asset_ids:
                layer.metadata_json["asset_id"] = raster_asset_ids[layer_id]

        storage = DataAssetStorage(MANAGED_ROOT)
        assets = (
            (
                "hongya_hazard_points_geojson",
                "洪雅县隐患点脱敏 GeoJSON",
                "矢量图层",
                "processed/hazard_points_sanitized.geojson",
                "EPSG:4326",
                "公共数据开放网",
            ),
            (
                "hongya_hazard_points_csv",
                "洪雅县隐患点脱敏 CSV",
                "文件",
                "processed/hazard_points_sanitized.csv",
                "EPSG:4326",
                "公共数据开放网",
            ),
            (
                "hongya_earthquakes_csv",
                "洪雅县周边地震目录 CSV",
                "文件",
                "raw/earthquakes/cenc_hongya_bbox_2009_2026.csv",
                "EPSG:4326",
                "中国地震台网",
            ),
            (
                "hongya_elevation_tif",
                "洪雅县 DEM 高程",
                "栅格图层",
                "processed/dem/elevation_epsg32648.tif",
                "EPSG:32648",
                "AWS Terrain Tiles / SRTM",
            ),
            (
                "hongya_slope_tif",
                "洪雅县坡度栅格",
                "栅格图层",
                "processed/dem/slope_epsg32648.tif",
                "EPSG:32648",
                "由 DEM 派生",
            ),
            (
                "hongya_aspect_tif",
                "洪雅县坡向栅格",
                "栅格图层",
                "processed/dem/aspect_epsg32648.tif",
                "EPSG:32648",
                "由 DEM 派生",
            ),
            (
                "hongya_relief_tif",
                "洪雅县地形起伏度栅格",
                "栅格图层",
                "processed/dem/relief_11cell_epsg32648.tif",
                "EPSG:32648",
                "由 DEM 派生",
            ),
            (
                "hongya_roads_geojson",
                "洪雅县道路辅助 GeoJSON",
                "矢量图层",
                "processed/context/osm_roads.geojson",
                "EPSG:4326",
                "OpenStreetMap",
            ),
            (
                "hongya_waterways_geojson",
                "洪雅县水系辅助 GeoJSON",
                "矢量图层",
                "processed/context/osm_waterways.geojson",
                "EPSG:4326",
                "OpenStreetMap",
            ),
            (
                "hongya_boundary_members_geojson",
                "洪雅县行政边界成员线 GeoJSON",
                "矢量图层",
                "processed/context/osm_hongya_admin_boundary_members.geojson",
                "EPSG:4326",
                "OpenStreetMap",
            ),
            (
                "hongya_regulation_moj_pdf",
                "地质灾害防治法规（司法部 PDF）",
                "文件",
                "raw/knowledge/geohazard_prevention_regulation_moj.pdf",
                "—",
                "司法部法规库",
            ),
            (
                "hongya_regulation_sichuan_pdf",
                "四川省地质灾害防治条例（PDF）",
                "文件",
                "raw/knowledge/sichuan_geohazard_prevention_regulation_2025.pdf",
                "—",
                "四川地方公开资料",
            ),
        )
        for asset_id, name, asset_type, relative, crs, source in assets:
            file_path = ROOT / relative
            content = file_path.read_bytes()
            suffix = file_path.suffix.lower()
            content_type = {
                ".csv": "text/csv",
                ".geojson": "application/geo+json",
                ".tif": "image/tiff",
                ".pdf": "application/pdf",
            }.get(suffix, "application/octet-stream")
            stored = storage.put_bytes(
                content, asset_id=asset_id, filename=file_path.name, content_type=content_type
            )
            metadata = {
                "crs": crs,
                "tags": ["洪雅县", "地质灾害", "真实数据", source],
                "owner": "admin",
                "size": _size_label(len(content)),
                "filename": stored["filename"],
                "content_type": stored["content_type"],
                "size_bytes": len(content),
                "checksum": stored["checksum"],
                "storage_uri": stored["storage_uri"],
                "preview_available": suffix in {".csv", ".geojson"},
                "scenario_id": SCENARIO_ID,
                "source_file": relative,
            }
            if suffix == ".tif":
                metadata["raster_statistics"] = _raster_statistics(file_path)
            asset = session.get(DataAsset, asset_id)
            if asset is None:
                asset = DataAsset(id=asset_id, name=name, asset_type=asset_type, source=source)
                session.add(asset)
            asset.name = name
            asset.asset_type = asset_type
            asset.source = source
            asset.project_id = PROJECT_ID
            asset.status = "published"
            asset.metadata_json = metadata
            asset.updated_at = now
        return {"assets": len(assets), "layers": len(layers)}


def run(governance_url: str, data_url: str) -> dict[str, Any]:
    counts = _import_postgis(data_url)
    _register_source(data_url)
    governance_counts = _register_governance(governance_url, data_url)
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
    parser.add_argument(
        "--governance-url",
        default=_admin_url(
            "QCOPILOT_GOVERNANCE_ADMIN_URL", "postgresql://postgres@localhost:5432/qcopilot"
        ),
    )
    parser.add_argument(
        "--data-url",
        default=_admin_url(
            "QCOPILOT_DATA_ADMIN_URL", "postgresql://postgres@localhost:5432/postgres"
        ),
    )
    args = parser.parse_args()
    print(json.dumps(run(args.governance_url, args.data_url), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
