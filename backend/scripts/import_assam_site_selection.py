"""Import the QGIS Assam multi-criteria site-selection sample.

The source is one public GeoPackage.  This importer keeps the original file
as a managed data asset, then mirrors its five vector layers into the governed
PostGIS schema so the existing layer API, map and workflow input resolver can
use them without exposing a client-controlled file path.

The importer is idempotent for the Assam-prefixed tables and layer IDs.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import psycopg
from psycopg.types.json import Jsonb
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.models import DataSource, Layer  # noqa: E402

PROJECT_ID = os.getenv("ASSAM_PROJECT_ID", "demo-project")
SOURCE_ID = os.getenv("ASSAM_SOURCE_ID", "source_assam_site_selection")
SCHEMA = "qcopilot_stage4"
ASSET_ID = os.getenv("ASSAM_ASSET_ID", "asset_6c70c5bc9c33")
LAYER_PREFIX = os.getenv("ASSAM_LAYER_PREFIX", "assam")
DEFAULT_DATABASE_URL = os.getenv(
    "STAGE4_DATABASE_URL",
    "postgresql://qcopilot:qcopilot-local-db-2026@database:5432/qcopilot",
)
DEFAULT_PATH = Path("/var/lib/qcopilot/data-assets") / f"{ASSET_ID}.gpkg"

LAYERS = (
    ("roads", "assam_roads", "道路", "MultiLineString", "roads"),
    ("protected_regions", "assam_protected_regions", "保护区", "MultiPolygon", "generic"),
    ("water_polygons", "assam_water_polygons", "水体面", "MultiPolygon", "waterways"),
    ("water_polylines", "assam_water_polylines", "水系线", "MultiLineString", "waterways"),
    ("boundary", "assam_boundary", "行政边界", "MultiPolygon", "boundary"),
)


def _db_url(value: str) -> str:
    return value.replace("postgresql+psycopg://", "postgresql://", 1)


def _engine_url(value: str) -> str:
    return value.replace("postgresql://", "postgresql+psycopg://", 1)


def _safe_table(name: str) -> str:
    if not name.replace("_", "").isalnum() or not name[0].isalpha():
        raise ValueError(f"unsafe table name: {name}")
    return name


def _json_properties(row: Any, geometry_column: str) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for key, value in row.items():
        if key == geometry_column:
            continue
        if hasattr(value, "item"):
            value = value.item()
        if value is None:
            values[str(key)] = None
        elif isinstance(value, float) and not math.isfinite(value):
            values[str(key)] = None
        elif isinstance(value, (str, int, float, bool)):
            values[str(key)] = value
        else:
            values[str(key)] = str(value)
    return values


def _import_layer(
    connection: psycopg.Connection[Any], path: Path, source_name: str, table: str
) -> int:
    frame = gpd.read_file(path, layer=source_name)
    if frame.crs is None:
        frame = frame.set_crs("EPSG:32646")
    frame = frame.to_crs("EPSG:4326")
    geometry_column = frame.geometry.name
    table = _safe_table(table)
    with connection.cursor() as cursor:
        # Keep rows belonging to other projects.  This makes the importer
        # safe for creating an independent copy of the scenario project.
        cursor.execute(
            f'''CREATE TABLE IF NOT EXISTS "{SCHEMA}"."{table}" (
                id bigint NOT NULL,
                project_id text NOT NULL,
                properties jsonb NOT NULL DEFAULT '{{}}'::jsonb,
                geom geometry(Geometry, 4326) NOT NULL
            )'''
        )
        cursor.execute(f'DELETE FROM "{SCHEMA}"."{table}" WHERE project_id = %s', (PROJECT_ID,))
        cursor.execute(
            f'CREATE INDEX IF NOT EXISTS "{table}_project_idx" ON "{SCHEMA}"."{table}" (project_id)'
        )
        cursor.execute(
            f'CREATE INDEX IF NOT EXISTS "{table}_geom_idx" ON "{SCHEMA}"."{table}" '
            "USING GIST (geom)"
        )
        rows = []
        for index, (_, row) in enumerate(frame.iterrows(), start=1):
            geometry = row[geometry_column]
            if geometry is None or geometry.is_empty:
                continue
            rows.append(
                (
                    index,
                    PROJECT_ID,
                    Jsonb(_json_properties(row, geometry_column)),
                    bytes(geometry.wkb),
                )
            )
        cursor.executemany(
            f'''INSERT INTO "{SCHEMA}"."{table}" (id, project_id, properties, geom)
                VALUES (%s, %s, %s, ST_GeomFromWKB(%s, 4326))''',
            rows,
        )
    return len(rows)


def _register_layers(database_url: str, path: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    with psycopg.connect(_db_url(database_url), autocommit=False) as connection:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"')
            cursor.execute("CREATE EXTENSION IF NOT EXISTS postgis")
        for source_name, table, _label, _geometry_type, _style_key in LAYERS:
            counts[table] = _import_layer(connection, path, source_name, table)
        connection.commit()

    now = datetime.now(UTC)
    engine = create_engine(_engine_url(database_url), pool_pre_ping=True)
    with Session(engine) as session:
        source = session.get(DataSource, SOURCE_ID)
        if source is None:
            source = DataSource(id=SOURCE_ID, created_at=now)
            session.add(source)
        source.name = "Assam 多指标选址 PostGIS 数据源"
        source.source_type = "postgresql_postgis"
        source.connection_ref = f"assam-site-selection-postgis-{PROJECT_ID}"
        source.status = "active"
        source.read_only = True
        source.project_scope_json = [PROJECT_ID]
        source.updated_at = now
        for source_name, table, label, geometry_type, style_key in LAYERS:
            layer_id = f"{LAYER_PREFIX}_{source_name}"
            layer = session.get(Layer, layer_id)
            if layer is None:
                layer = Layer(
                    id=layer_id,
                    project_id=PROJECT_ID,
                    name=f"Assam · {label}",
                    layer_type="vector",
                )
                session.add(layer)
            layer.project_id = PROJECT_ID
            layer.name = f"Assam · {label}"
            layer.layer_type = "vector"
            layer.visible = source_name in {"boundary", "roads", "water_polygons"}
            layer.metadata_json = {
                "category": "Assam 选址测试数据",
                "source": "GeoPackage → PostGIS",
                "source_crs": "EPSG:4326",
                "geometry_type": geometry_type,
                "table": table,
                "data_source_id": SOURCE_ID,
                "style_key": style_key,
                "feature_key": f"{LAYER_PREFIX}_{source_name}",
                "gpkg_layer": source_name,
                "asset_id": ASSET_ID,
                "feature_count": counts[table],
                "scenario_id": "assam_site_selection",
            }
        session.commit()
    engine.dispose()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--database-url", default=DEFAULT_DATABASE_URL)
    args = parser.parse_args()
    if not args.path.is_file():
        raise SystemExit(f"GeoPackage not found: {args.path}")
    result = _register_layers(args.database_url, args.path)
    print(
        json.dumps(
            {"project_id": PROJECT_ID, "source_id": SOURCE_ID, "layers": result}, indent=2
        )
    )


if __name__ == "__main__":
    main()
