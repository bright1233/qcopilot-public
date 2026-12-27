"""Real Hongya scenario checks used by the map optimization baseline."""

from __future__ import annotations

from pathlib import Path

import psycopg
import rasterio
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import DataAsset, Layer
from app.services.data_asset_storage import DataAssetStorage
from app.services.layer_style import (
    build_style_metadata,
    resolve_layer_style_key,
)

PROJECT_ID = "project_hongya_geohazard"


def _stage4_url() -> str:
    return settings.stage4_database_url.replace("postgresql+psycopg://", "postgresql://", 1)


def test_hongya_layer_style_mapping_prioritizes_earthquake_semantics() -> None:
    assert (
        resolve_layer_style_key(
            layer_id="layer_hongya_earthquakes",
            name="洪雅县周边地震目录",
            category="地震辅助",
            geometry_type="Point",
            feature_key="deposits",
        )
        == "earthquakes"
    )
    assert resolve_layer_style_key(
        layer_id="layer_hongya_hazard_points",
        name="洪雅县地质灾害隐患点",
        category="隐患点",
        geometry_type="Point",
    ) == "hazards"


def test_hongya_danger_level_mapping_uses_real_values() -> None:
    config = build_style_metadata(
        layer_id="layer_hongya_hazard_points",
        name="洪雅县地质灾害隐患点",
        category="隐患点",
        layer_type="point",
        geometry_type="Point",
        feature_key=None,
        explicit_style_key=None,
        is_ai=False,
        metadata={"table": "qcopilot_stage4.hongya_hazard_points"},
    )
    palette = config["style_config"]["palette"]
    assert palette["小型"] == "#22C55E"
    assert palette["中型"] == "#F59E0B"
    assert palette["大型"] == "#EF4444"
    assert config["style_config"]["unknown_color"] == "#94A3B8"


def test_hongya_real_feature_profile() -> None:
    expected = {
        "hongya_hazard_points": 249,
        "hongya_earthquakes": 20,
        "hongya_osm_roads": 2891,
        "hongya_osm_waterways": 368,
        "hongya_admin_boundary_members": 13,
    }
    with psycopg.connect(_stage4_url()) as connection:
        with connection.cursor() as cursor:
            for table, total in expected.items():
                cursor.execute(
                    f'SELECT count(*) FROM "{settings.stage4_schema_name}"."{table}" '
                    "WHERE project_id = %s",
                    (PROJECT_ID,),
                )
                assert cursor.fetchone()[0] == total
            cursor.execute(
                f'SELECT min(magnitude), max(magnitude) FROM '
                f'"{settings.stage4_schema_name}"."hongya_earthquakes" '
                "WHERE project_id = %s",
                (PROJECT_ID,),
            )
            assert cursor.fetchone() == (3.0, 5.1)
            cursor.execute(
                f'SELECT array_agg(danger_level ORDER BY danger_level) FROM '
                f'"{settings.stage4_schema_name}"."hongya_hazard_points" '
                "WHERE project_id = %s",
                (PROJECT_ID,),
            )
            assert set(cursor.fetchone()[0]) == {"小型", "中型"}


def test_hongya_real_raster_metadata_is_readable() -> None:
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    root = (
        Path(settings.data_asset_root)
        if settings.data_asset_root
        else Path(settings.workflow_artifact_root) / "data-assets"
    )
    storage = DataAssetStorage(root)
    with Session(engine) as session:
        layers = session.scalars(
            select(Layer).where(Layer.project_id == PROJECT_ID, Layer.layer_type == "raster")
        ).all()
        assert len(layers) == 4
        for layer in layers:
            asset_id = (layer.metadata_json or {}).get("asset_id")
            asset = session.get(DataAsset, asset_id)
            assert asset is not None
            path = storage.path_for_asset(asset.id, (asset.metadata_json or {}).get("filename"))
            with rasterio.open(path) as dataset:
                stats = dataset.stats()[0]
                assert dataset.crs is not None
                assert dataset.width > 0 and dataset.height > 0
                assert dataset.nodata is not None
                assert stats.min <= stats.max


def test_hongya_raster_layers_are_independently_enabled() -> None:
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    with Session(engine) as session:
        layers = session.scalars(
            select(Layer).where(Layer.project_id == PROJECT_ID, Layer.layer_type == "raster")
        ).all()
        assert {layer.id for layer in layers} == {
            "layer_hongya_elevation",
            "layer_hongya_slope",
            "layer_hongya_aspect",
            "layer_hongya_relief",
        }
        assert all(layer.visible for layer in layers)
        assert all(float((layer.metadata_json or {}).get("opacity", 0)) == 0.45 for layer in layers)
