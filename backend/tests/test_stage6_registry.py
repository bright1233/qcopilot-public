from app.workflow.registry import build_gis_tool_registry, port_compatible


def test_registry_contains_controlled_vector_and_raster_catalog() -> None:
    registry = build_gis_tool_registry()
    names = {tool.name for tool in registry.list(enabled_only=True)}
    assert "vector.buffer" in names
    assert "vector.fix_geometries" in names
    assert "raster.slope" in names
    assert "raster.hillshade" in names
    assert "raster.zonal_statistics" in names
    assert "raster.weighted_overlay" in names
    assert "python.execute" not in names
    assert all(
        tool.handler.startswith(("vector_tools.", "raster_tools.")) for tool in registry.list()
    )


def test_port_compatibility_is_explicit() -> None:
    assert port_compatible("LineString", "VectorLayer")
    assert port_compatible("DEM", "RasterLayer")
    assert port_compatible("RasterLayer", "AnyRaster")
    assert not port_compatible("String", "VectorLayer")


def test_algorithm_catalog_covers_every_registered_gis_tool() -> None:
    from app.algorithm.catalog import algorithm_catalog

    registry = build_gis_tool_registry()
    algorithm_catalog.sync_registry(registry)
    catalog_ids = {item["id"] for item in algorithm_catalog.list()}

    assert catalog_ids.issuperset({item.name for item in registry.list()})
