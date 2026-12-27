from __future__ import annotations

import json
from pathlib import Path

import rasterio

ROOT = Path(__file__).resolve().parents[2] / "data" / "shandong_zhaoyuan_gold_targeting"


def _feature_count(relative: str) -> int:
    document = json.loads((ROOT / relative).read_text(encoding="utf-8"))
    assert document["type"] == "FeatureCollection"
    return len(document["features"])


def test_zhaoyuan_manifest_records_real_source_counts() -> None:
    manifest = json.loads((ROOT / "metadata" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["scenario_id"] == "shandong_zhaoyuan_gold_targeting"
    assert manifest["quality"]["synthetic_features"] is False
    assert manifest["counts"] == {
        "mrds_bbox": 15,
        "gold_deposits_regional": 10,
        "gold_deposits": 2,
        "major_roads": 1616,
        "waterways": 99,
        "active_faults": 73,
        "active_faults_source_total": 1470,
    }


def test_zhaoyuan_vector_assets_have_expected_counts() -> None:
    assert _feature_count("processed/deposits/zhaoyuan_gold_deposits.geojson") == 2
    assert _feature_count("processed/context/zhaoyuan_boundary.geojson") == 1
    assert _feature_count("processed/context/zhaoyuan_major_roads.geojson") == 1616
    assert _feature_count("processed/context/zhaoyuan_waterways.geojson") == 99
    assert _feature_count("processed/context/zhaoyuan_active_faults.geojson") == 73


def test_zhaoyuan_rasters_are_readable_and_projected() -> None:
    raster_names = (
        "zhaoyuan_elevation_utm51.tif",
        "zhaoyuan_slope.tif",
        "zhaoyuan_aspect.tif",
        "zhaoyuan_relief_11cell.tif",
    )
    for name in raster_names:
        with rasterio.open(ROOT / "processed" / "dem" / name) as dataset:
            assert dataset.crs is not None
            assert dataset.crs.to_epsg() == 32651
            assert dataset.width > 100
            assert dataset.height > 100
