import geopandas as gpd
import numpy as np
from rasterio.transform import from_origin
from shapely.geometry import Point

from app.workflow.artifacts import ArtifactStore
from app.workflow.raster_tools import RasterData, RasterioToolAdapter
from app.workflow.runtime import ExecutionContext
from app.workflow.vector_tools import GeoPandasToolAdapter


def _points() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {"value": [1.0, 2.0, 8.0, 9.0]},
        geometry=[Point(5, 25), Point(15, 25), Point(25, 15), Point(25, 5)],
        crs="EPSG:3857",
    )


def _template() -> RasterData:
    return RasterData(
        np.ones((1, 3, 3), dtype=np.float32),
        {
            "driver": "GTiff",
            "height": 3,
            "width": 3,
            "count": 1,
            "dtype": "float32",
            "crs": "EPSG:3857",
            "transform": from_origin(0, 30, 10, 10),
            "nodata": -9999,
        },
    )


def test_local_moran_adds_lisa_columns() -> None:
    result = GeoPandasToolAdapter().local_moran_i(
        {"input": _points()},
        {"value_field": "value", "neighbors": 2},
        ExecutionContext("run_lisa", "project_001"),
    )

    assert {"local_moran_i", "lisa_z", "lisa_cluster"}.issubset(result.columns)
    assert len(result) == 4
    assert np.isfinite(result["local_moran_i"]).all()


def test_kernel_density_and_kriging_return_rasters() -> None:
    adapter = RasterioToolAdapter()
    context = ExecutionContext("run_surface", "project_001")
    points = _points()
    density = adapter.kernel_density(
        {"points": points, "template": _template()},
        {"bandwidth": 10},
        context,
    )
    kriging = adapter.kriging_interpolation(
        {"points": points, "template": _template()},
        {"value_field": "value", "neighbors": 4, "range": 20, "sill": 4},
        context,
    )

    assert density.array.shape == (1, 3, 3)
    assert float(density.array.max()) > 0
    assert kriging.array.shape == (1, 3, 3)
    assert np.isfinite(kriging.array).all()


def test_least_cost_path_publishes_line_artifact(tmp_path) -> None:
    adapter = RasterioToolAdapter(ArtifactStore(tmp_path))
    origins = gpd.GeoDataFrame({"id": [1]}, geometry=[Point(5, 25)], crs="EPSG:3857")
    destination = gpd.GeoDataFrame({"id": [2]}, geometry=[Point(25, 5)], crs="EPSG:3857")
    result = adapter.least_cost_path(
        {"cost": _template(), "origins": origins, "destination": destination},
        {},
        ExecutionContext("run_path", "project_001", artifact_store=ArtifactStore(tmp_path)),
    )

    assert result.outputs["output"].artifact_type == "vector"
    assert result.outputs["output"].geometry_type == "LineString"
    assert result.metrics["feature_count"] == 1
