"""Copy governed administrative regions from Stage4 PostGIS into the catalog."""

from __future__ import annotations

import argparse
import hashlib
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, select, text
from sqlalchemy.orm import sessionmaker

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings  # noqa: E402
from app.db.models import SpatialRegion, SpatialRegionAlias  # noqa: E402
from app.db.session import build_engine  # noqa: E402


def _region_id(source_table: str, source_id: str) -> str:
    digest = hashlib.sha256(f"{source_table}:{source_id}".encode()).hexdigest()[:32]
    return f"region_{digest}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-schema", default=settings.stage4_schema_name)
    parser.add_argument("--source-table", default="admin_regions")
    args = parser.parse_args()

    source_engine = build_engine(settings.stage4_database_url)
    target_engine = build_engine(settings.database_url)
    source_ref = f"{args.source_schema}.{args.source_table}"
    with source_engine.connect() as connection:
        rows = connection.execute(
            text(
                f"""
                select id, name, code, project_id,
                       ST_AsText(geom) as geometry,
                       ST_SRID(geom) as srid
                from \"{args.source_schema}\".\"{args.source_table}\"
                order by id
                """
            )
        ).mappings().all()

    now = datetime.now(UTC)
    with sessionmaker(bind=target_engine, expire_on_commit=False)() as session:
        existing_region_ids = list(
            session.scalars(
                select(SpatialRegion.id).where(SpatialRegion.source_table == source_ref)
            )
        )
        if existing_region_ids:
            session.execute(
                delete(SpatialRegionAlias).where(
                    SpatialRegionAlias.region_id.in_(existing_region_ids)
                )
            )
        session.execute(delete(SpatialRegion).where(SpatialRegion.source_table == source_ref))
        for row in rows:
            name = str(row["name"] or "").strip()
            short_name = name.removesuffix("市").removesuffix("县")
            region_id = _region_id(source_ref, str(row["id"]))
            session.add(
                SpatialRegion(
                    id=region_id,
                    name=name,
                    name_short=short_name,
                    region_type="administrative",
                    region_type_name="行政区",
                    source_table=source_ref,
                    source_id=str(row["id"]),
                    region_code=str(row["code"] or "") or None,
                    geometry=row["geometry"],
                    metadata_json={
                        "project_id": row["project_id"],
                        "srid": row["srid"],
                        "aliases": [short_name],
                    },
                    created_at=now,
                    updated_at=now,
                )
            )
            aliases = {name, short_name, str(row["code"] or "").strip()}
            aliases.discard("")
            for alias in sorted(aliases):
                alias_id = hashlib.sha256(f"{region_id}:{alias}".encode()).hexdigest()[:32]
                session.add(
                    SpatialRegionAlias(
                        id=f"region_alias_{alias_id}",
                        region_id=region_id,
                        alias=alias,
                        alias_type="source" if alias == name else "short_name",
                        confidence=1.0 if alias == name else 0.98,
                        source=source_ref,
                        status="published",
                        created_at=now,
                        updated_at=now,
                    )
                )
        session.commit()
    print({"source_table": source_ref, "region_count": len(rows), "target": "control_catalog"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
