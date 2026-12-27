import geopandas as gpd
import numpy as np
from rasterio.transform import from_origin
from shapely.geometry import LineString, Point, box

from app.workflow.raster_tools import RasterCatalog, RasterData, build_raster_handler
from app.workflow.runtime import ExecutionContext
from app.workflow.vector_tools import GeoDataCatalog, build_vector_handler


def _raster() -> RasterData:
    return RasterData(
        np.arange(25, dtype=np.float32).reshape(1, 5, 5),
        {
            "driver": "GTiff",
            "height": 5,
            "width": 5,
            "count": 1,
            "dtype": "float32",
            "crs": "EPSG:3857",
            "transform": from_origin(0, 5, 1, 1),
            "nodata": -9999.0,
        },
    )


def test_vector_spatial_batch_methods_keep_crs_and_geometry() -> None:
    frame = gpd.GeoDataFrame(
        {"id": [1, 2]},
        geometry=[box(0, 0, 2, 2), box(2, 0, 4, 2)],
        crs="EPSG:3857",
    )
    context = ExecutionContext("run", "project", data_catalog=GeoDataCatalog({"source": frame}))
    handler = build_vector_handler()
    centroids = handler.centroids({"input": "source"}, {}, context)
    assert list(centroids.geometry.geom_type) == ["Point", "Point"]
    hull = handler.convex_hull({"input": "source"}, {}, context)
    assert hull.crs.to_string() == "EPSG:3857"
    assert hull.geometry.iloc[0].area == 8


def test_raster_terrain_and_normalization_methods_are_deterministic() -> None:
    source = _raster()
    context = ExecutionContext("run", "project", data_catalog=RasterCatalog({"source": source}))
    handler = build_raster_handler()
    normalized = handler.normalize({"input": "source"}, {}, context)
    assert float(normalized.array.min()) >= 0
    assert float(normalized.array.max()) <= 1
    tpi = handler.tpi({"dem": "source"}, {"size": 3}, context)
    tri = handler.tri({"dem": "source"}, {"size": 3}, context)
    assert tpi.array.shape == (1, 5, 5)
    assert np.all(tri.array >= 0)


def test_vector_conversion_sampling_and_neighborhood_algorithms() -> None:
    polygons = gpd.GeoDataFrame(
        {"id": [1, 2]},
        geometry=[box(0, 0, 2, 2), box(4, 0, 6, 2)],
        crs="EPSG:3857",
    )
    lines = gpd.GeoDataFrame(geometry=[LineString([(0, 0), (10, 0)])], crs="EPSG:3857")
    points = gpd.GeoDataFrame(geometry=[Point(0, 0), Point(5, 0), Point(2, 4)], crs="EPSG:3857")
    context = ExecutionContext(
        "run",
        "project",
        data_catalog=GeoDataCatalog({"polygons": polygons, "lines": lines, "points": points}),
    )
    handler = build_vector_handler()

    boundaries = handler.polygon_to_line({"input": "polygons"}, {}, context)
    assert boundaries.geometry.geom_type.isin(["LineString", "MultiLineString"]).all()
    samples = handler.points_along_lines(
        {"input": "lines"}, {"interval": 4, "include_end": True}, context
    )
    assert list(samples["distance"]) == [0, 4, 8, 10]
    bounding = handler.minimum_bounding_geometry(
        {"input": "polygons"}, {"geometry_type": "envelope"}, context
    )
    assert len(bounding) == 1
    assert bounding.geometry.iloc[0].bounds == (0.0, 0.0, 6.0, 2.0)
    voronoi = handler.voronoi({"input": "points"}, {}, context)
    assert len(voronoi) == 3
    assert voronoi.geometry.geom_type.eq("Polygon").all()

    center = handler.mean_center({"input": "points"}, {}, context)
    assert center.geometry.iloc[0].x == 7 / 3
    central = handler.central_feature({"input": "points"}, {}, context)
    assert len(central) == 1
    ellipse = handler.standard_deviation_ellipse(
        {"input": "points"}, {"standard_deviations": 1}, context
    )
    assert ellipse.geometry.iloc[0].area > 0
    nearest = handler.nearest_neighbor_index({"input": "points"}, {}, context)
    assert nearest.metrics["feature_count"] == 3
    assert nearest.metrics["nearest_neighbor_ratio"] > 0


def test_raster_stack_bands_requires_aligned_inputs() -> None:
    first = _raster()
    second = RasterData(np.full((1, 5, 5), 2, dtype=np.float32), first.profile.copy())
    context = ExecutionContext(
        "run", "project", data_catalog=RasterCatalog({"one": first, "two": second})
    )
    output = build_raster_handler().stack_bands({"raster_1": "one", "raster_2": "two"}, {}, context)
    assert output.array.shape == (2, 5, 5)


def test_point_interpolation_batch_uses_template_grid_and_nodata() -> None:
    template = _raster()
    points = gpd.GeoDataFrame(
        {"value": [0.0, 10.0, 20.0, 30.0]},
        geometry=[Point(0.5, 4.5), Point(4.5, 4.5), Point(0.5, 0.5), Point(4.5, 0.5)],
        crs="EPSG:3857",
    )
    catalog = RasterCatalog({"template": template})
    catalog.put("points", points)
    context = ExecutionContext("run", "project", data_catalog=catalog)
    handler = build_raster_handler()

    nearest = handler.nearest_interpolation(
        {"points": "points", "template": "template"}, {"value_field": "value"}, context
    )
    tin = handler.tin_interpolation(
        {"points": "points", "template": "template"}, {"value_field": "value"}, context
    )
    rbf = handler.rbf_interpolation(
        {"points": "points", "template": "template"},
        {"value_field": "value", "kernel": "thin_plate_spline", "smoothing": 0.1},
        context,
    )

    assert nearest.array.shape == tin.array.shape == rbf.array.shape == (1, 5, 5)
    assert nearest.array[0, 0, 0] == 0
    assert np.isfinite(tin.array).all()
    assert np.isfinite(rbf.array).all()


def test_points_along_lines_supports_postgis_geometry_column_name() -> None:
    frame = gpd.GeoDataFrame(
        {"id": [1]},
        geometry=[LineString([(0, 0), (10, 0)])],
        crs="EPSG:3857",
    ).rename_geometry("geom")
    context = ExecutionContext(
        "run", "project", data_catalog=GeoDataCatalog({"postgis_lines": frame})
    )
    output = build_vector_handler().points_along_lines(
        {"input": "postgis_lines"}, {"interval": 5}, context
    )
    assert list(output["distance"]) == [0, 5, 10]
    assert output.geometry.name == "geometry"


def test_hydrology_batch_fills_depression_and_accumulates_d8_flow() -> None:
    dem = RasterData(
        np.array([[[10, 10, 10], [10, 0, 10], [10, 10, 10]]], dtype=np.float32),
        {
            **_raster().profile,
            "height": 3,
            "width": 3,
            "transform": from_origin(0, 3, 1, 1),
        },
    )
    catalog = RasterCatalog({"dem": dem})
    context = ExecutionContext("run", "project", data_catalog=catalog)
    handler = build_raster_handler()
    filled = handler.fill_sinks({"dem": "dem"}, {}, context)
    assert filled.array[0, 1, 1] == 10

    sloping = RasterData(
        np.array([[[9, 8, 7], [6, 5, 4], [3, 2, 1]]], dtype=np.float32),
        dem.profile.copy(),
    )
    catalog.put("slope", sloping)
    direction = handler.flow_direction_d8({"dem": "slope"}, {}, context)
    catalog.put("direction", direction)
    accumulation = handler.flow_accumulation(
        {"flow_direction": "direction"}, {}, context
    )
    assert direction.array[0, 2, 2] == 0
    assert accumulation.array[0, 2, 2] == 9


def test_network_batch_calculates_shortest_path_and_service_area() -> None:
    network = gpd.GeoDataFrame(
        geometry=[
            LineString([(0, 0), (10, 0), (20, 0)]),
            LineString([(10, 0), (10, 10)]),
        ],
        crs="EPSG:3857",
    )
    origins = gpd.GeoDataFrame(geometry=[Point(0, 0)], crs=network.crs)
    destinations = gpd.GeoDataFrame(geometry=[Point(20, 0)], crs=network.crs)
    context = ExecutionContext(
        "run",
        "project",
        data_catalog=GeoDataCatalog(
            {"network": network, "origins": origins, "destinations": destinations}
        ),
    )
    handler = build_vector_handler()
    path = handler.network_shortest_path(
        {"network": "network", "origins": "origins", "destinations": "destinations"},
        {},
        context,
    )
    area = handler.network_service_area(
        {"network": "network", "origins": "origins"},
        {"max_distance": 11},
        context,
    )
    assert path.geometry.iloc[0].length == 20
    assert path["total_cost"].iloc[0] == 20
    assert len(area) == 1
