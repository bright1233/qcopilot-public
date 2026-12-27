import geopandas as gpd
import numpy as np
from rasterio.transform import from_origin
from shapely.geometry import Point

from app.workflow.raster_tools import RasterData, RasterioToolAdapter
from app.workflow.runtime import ExecutionContext


def test_cost_distance_uses_multi_source_dijkstra() -> None:
    raster = RasterData(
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
    origins = gpd.GeoDataFrame({"id": [1]}, geometry=[Point(5, 25)], crs="EPSG:3857")
    result = RasterioToolAdapter().cost_distance(
        {"cost": raster, "origins": origins}, {}, ExecutionContext("run_cost", "project_001")
    )

    assert result.array.shape == (1, 3, 3)
    assert result.array[0, 0, 0] == 0
    assert result.array[0, 2, 2] > 0
