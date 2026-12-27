import geopandas as gpd
import numpy as np
from shapely.geometry import Point

from app.workflow.artifacts import ArtifactStore
from app.workflow.runtime import ExecutionContext
from app.workflow.vector_tools import GeoPandasToolAdapter


def _points() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"value": [1.0, 2.0, 8.0, 9.0], "cost": [9.0, 6.0, 3.0, 1.0]},
        geometry=[Point(0, 0), Point(1, 0), Point(10, 0), Point(11, 0)],
        crs="EPSG:3857",
    )


def test_moran_i_generates_auditable_table(tmp_path) -> None:
    adapter = GeoPandasToolAdapter(ArtifactStore(tmp_path))
    result = adapter.moran_i(
        {"input": _points()},
        {"value_field": "value", "neighbors": 1},
        ExecutionContext("run_moran", "project_001", artifact_store=ArtifactStore(tmp_path)),
    )

    assert result.metrics["feature_count"] == 4
    assert result.metrics["neighbors"] == 1
    assert np.isfinite(result.metrics["moran_i"])
    assert result.outputs["output"].artifact_type == "table"


def test_hotspot_and_weighted_site_score_are_reproducible() -> None:
    adapter = GeoPandasToolAdapter()
    context = ExecutionContext("run_stats", "project_001")

    hotspots = adapter.hotspot_gi_star(
        {"input": _points()}, {"value_field": "value", "neighbors": 1}, context
    )
    ranked = adapter.weighted_site_score(
        {"candidates": _points()},
        {"weights": {"value": 0.7, "cost": 0.3}, "higher_is_better": {"cost": False}},
        context,
    )

    assert {"gi_star_z", "gi_star_class"}.issubset(hotspots.columns)
    assert ranked.loc[ranked["site_rank"].idxmin(), "value"] == 9.0
    assert ranked["site_score"].between(0, 1).all()
