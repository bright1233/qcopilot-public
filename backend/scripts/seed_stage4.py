"""Create the isolated, repeatable Stage 4 PostGIS seed dataset.

This script is development setup only. The read-only query engine never uses
the DDL or seed-writing paths defined here.
"""

from __future__ import annotations

import json
import os
from typing import Any

from sqlalchemy import create_engine, text

from app.data_query.catalog import DataSourceCatalog

SCHEMA = os.getenv("STAGE4_SCHEMA_NAME", "qcopilot_stage4")
SRID = 4490


def _database_url() -> str:
    return os.getenv(
        "STAGE4_DATABASE_URL",
        "postgresql+psycopg://postgres@localhost:5432/postgres",
    )


TABLES: dict[str, str] = {
    "deposits": f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA}.deposits (
            id text PRIMARY KEY,
            name text NOT NULL,
            mineral_type text NOT NULL,
            deposit_type text NOT NULL,
            scale text NOT NULL,
            project_id text NOT NULL,
            geom geometry(Point, {SRID}) NOT NULL
        )
    """,
    "faults": f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA}.faults (
            id text PRIMARY KEY,
            name text NOT NULL,
            fault_type text NOT NULL,
            strike numeric NOT NULL,
            length_km numeric NOT NULL,
            project_id text NOT NULL,
            geom geometry(LineString, {SRID}) NOT NULL
        )
    """,
    "geochem_samples": f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA}.geochem_samples (
            id text PRIMARY KEY,
            sample_no text NOT NULL,
            au_ppb numeric NOT NULL,
            ag_ppm numeric NOT NULL,
            cu_ppm numeric NOT NULL,
            project_id text NOT NULL,
            geom geometry(Point, {SRID}) NOT NULL
        )
    """,
    "admin_regions": f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA}.admin_regions (
            id text PRIMARY KEY,
            name text NOT NULL,
            code text NOT NULL,
            project_id text NOT NULL,
            geom geometry(Polygon, {SRID}) NOT NULL
        )
    """,
    "prediction_zones": f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA}.prediction_zones (
            id text PRIMARY KEY,
            name text NOT NULL,
            probability numeric NOT NULL,
            project_id text NOT NULL,
            geom geometry(Polygon, {SRID}) NOT NULL
        )
    """,
}

SEED_ROWS: dict[str, list[dict[str, Any]]] = {
    "deposits": [
        {
            "id": "dep_001",
            "name": "焦家金矿",
            "mineral_type": "gold",
            "deposit_type": "蚀变岩型",
            "scale": "large",
            "project_id": "project_001",
            "wkt": "POINT(120.0000 37.0000)",
        },
        {
            "id": "dep_002",
            "name": "玲珑金矿",
            "mineral_type": "gold",
            "deposit_type": "石英脉型",
            "scale": "medium",
            "project_id": "project_001",
            "wkt": "POINT(120.0350 37.0200)",
        },
        {
            "id": "dep_003",
            "name": "铜岭铜矿",
            "mineral_type": "copper",
            "deposit_type": "斑岩型",
            "scale": "medium",
            "project_id": "project_001",
            "wkt": "POINT(120.0850 37.0750)",
        },
        {
            "id": "dep_004",
            "name": "小秦岭金矿点",
            "mineral_type": "gold",
            "deposit_type": "石英脉型",
            "scale": "small",
            "project_id": "project_002",
            "wkt": "POINT(110.5000 34.5000)",
        },
    ],
    "faults": [
        {
            "id": "fault_001",
            "name": "焦家断裂",
            "fault_type": "区域性断裂",
            "strike": 45,
            "length_km": 18.4,
            "project_id": "project_001",
            "wkt": "LINESTRING(119.9800 36.9800,120.0600 37.0600)",
        },
        {
            "id": "fault_002",
            "name": "玲珑断裂",
            "fault_type": "控矿断裂",
            "strike": 90,
            "length_km": 12.1,
            "project_id": "project_001",
            "wkt": "LINESTRING(119.9800 37.0250,120.1000 37.0250)",
        },
        {
            "id": "fault_003",
            "name": "小秦岭断裂",
            "fault_type": "区域性断裂",
            "strike": 30,
            "length_km": 22.0,
            "project_id": "project_002",
            "wkt": "LINESTRING(110.4500 34.4500,110.5500 34.5500)",
        },
    ],
    "geochem_samples": [
        {
            "id": "sample_001",
            "sample_no": "JG-AU-001",
            "au_ppb": 185,
            "ag_ppm": 2.4,
            "cu_ppm": 38,
            "project_id": "project_001",
            "wkt": "POINT(120.0100 37.0050)",
        },
        {
            "id": "sample_002",
            "sample_no": "JG-AU-002",
            "au_ppb": 92,
            "ag_ppm": 1.8,
            "cu_ppm": 44,
            "project_id": "project_001",
            "wkt": "POINT(120.0250 37.0150)",
        },
        {
            "id": "sample_003",
            "sample_no": "JG-AU-003",
            "au_ppb": 246,
            "ag_ppm": 3.1,
            "cu_ppm": 57,
            "project_id": "project_001",
            "wkt": "POINT(120.0700 37.0400)",
        },
        {
            "id": "sample_004",
            "sample_no": "XQ-AU-001",
            "au_ppb": 130,
            "ag_ppm": 2.0,
            "cu_ppm": 29,
            "project_id": "project_002",
            "wkt": "POINT(110.5100 34.5100)",
        },
    ],
    "admin_regions": [
        {
            "id": "admin_001",
            "name": "招远市",
            "code": "370685",
            "project_id": "project_001",
            "wkt": (
                "POLYGON((119.9500 36.9500,120.1200 36.9500,"
                "120.1200 37.1200,119.9500 37.1200,119.9500 36.9500))"
            ),
        },
        {
            "id": "admin_002",
            "name": "小秦岭试验区",
            "code": "TEST-002",
            "project_id": "project_002",
            "wkt": (
                "POLYGON((110.4000 34.4000,110.6000 34.4000,"
                "110.6000 34.6000,110.4000 34.6000,110.4000 34.4000))"
            ),
        },
    ],
    "prediction_zones": [
        {
            "id": "zone_001",
            "name": "胶东高概率预测区",
            "probability": 0.82,
            "project_id": "project_001",
            "wkt": (
                "POLYGON((119.9800 36.9800,120.0800 36.9800,"
                "120.0800 37.0800,119.9800 37.0800,119.9800 36.9800))"
            ),
        },
        {
            "id": "zone_002",
            "name": "胶东中概率预测区",
            "probability": 0.58,
            "project_id": "project_001",
            "wkt": (
                "POLYGON((120.0800 36.9800,120.1200 36.9800,"
                "120.1200 37.0800,120.0800 37.0800,120.0800 36.9800))"
            ),
        },
        {
            "id": "zone_003",
            "name": "小秦岭预测区",
            "probability": 0.71,
            "project_id": "project_002",
            "wkt": (
                "POLYGON((110.4500 34.4500,110.5500 34.4500,"
                "110.5500 34.5500,110.4500 34.5500,110.4500 34.4500))"
            ),
        },
    ],
}


def seed() -> dict[str, Any]:
    engine = create_engine(_database_url(), pool_pre_ping=True)
    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
        connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        for statement in TABLES.values():
            connection.execute(text(statement))
        for table in TABLES:
            connection.execute(text(f"TRUNCATE TABLE {SCHEMA}.{table} CASCADE"))
        for table, rows in SEED_ROWS.items():
            columns = [key for key in rows[0] if key != "wkt"]
            column_sql = ", ".join(columns + ["geom"])
            value_sql = ", ".join(f":{column}" for column in columns)
            statement = text(
                f"INSERT INTO {SCHEMA}.{table} ({column_sql}) "
                f"VALUES ({value_sql}, ST_GeomFromText(:wkt, {SRID}))"
            )
            for row in rows:
                connection.execute(statement, row)
        for table in TABLES:
            connection.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS {table}_project_idx "
                    f"ON {SCHEMA}.{table} (project_id)"
                )
            )
            connection.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS {table}_geom_gist_idx "
                    f"ON {SCHEMA}.{table} USING GIST (geom)"
                )
            )
        counts = {
            table: connection.execute(text(f"SELECT count(*) FROM {SCHEMA}.{table}")).scalar_one()
            for table in TABLES
        }
        postgis_version = connection.execute(text("SELECT PostGIS_Version()")).scalar_one()
    catalog = DataSourceCatalog(_database_url())
    catalog.upsert(
        source_id="stage4-postgis-local",
        name="Stage 4 PostGIS Seed",
        connection_ref="stage4-local",
        project_scope=["project_001", "project_002"],
    )
    return {
        "schema": SCHEMA,
        "srid": SRID,
        "postgis_version": postgis_version,
        "counts": counts,
        "data_source_id": "stage4-postgis-local",
    }


if __name__ == "__main__":
    print(json.dumps(seed(), ensure_ascii=False, indent=2))
