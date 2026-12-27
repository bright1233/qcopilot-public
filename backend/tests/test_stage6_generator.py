from app.agent.graph import resolve_selected_layer_descriptors
from app.workflow.generator import ExistingWorkflowSearch, WorkflowGenerator, WorkflowRepair
from app.workflow.registry import build_gis_tool_registry
from app.workflow.schemas import LayerDescriptor, RasterMetadata
from app.workflow.validators import ValidationContext, WorkflowValidator


def test_generator_builds_registry_grounded_buffer_workflow() -> None:
    registry = build_gis_tool_registry()
    generator = WorkflowGenerator(registry)
    faults = LayerDescriptor(
        id="faults",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:4326",
    )
    draft = generator.generate(
        "对断层做2km缓冲",
        project_id="project_001",
        selected_layers=[faults],
    )
    assert [node.tool_name for node in draft.definition.nodes] == [
        "vector.reproject",
        "vector.buffer",
    ]
    assert draft.validation.valid


def test_repair_is_bounded_and_only_inserts_explicit_reproject() -> None:
    registry = build_gis_tool_registry()
    validator = WorkflowValidator(registry)
    generator = WorkflowGenerator(registry, validator)
    layer = LayerDescriptor(
        id="faults",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:4326",
    )
    draft = generator.generate("对断层做2km缓冲", project_id="project_001", selected_layers=[layer])
    assert draft.validation.valid
    no_reproject = draft.definition.model_copy(deep=True)
    no_reproject.nodes = [
        node for node in no_reproject.nodes if node.tool_name != "vector.reproject"
    ]
    no_reproject.nodes[0].inputs["input"] = {"layer_id": "faults"}
    no_reproject.edges = []
    failed = validator.validate(
        no_reproject,
        ValidationContext(project_id="project_001", layers={"faults": layer}),
    )
    repaired = WorkflowRepair(validator).repair(
        no_reproject,
        failed,
        ValidationContext(project_id="project_001", layers={"faults": layer}),
    )
    assert repaired.repair_attempts == 1
    assert repaired.validation.valid
    assert any(node.tool_name == "vector.reproject" for node in repaired.definition.nodes)


def test_existing_workflow_search_prefers_tool_sequence() -> None:
    registry = build_gis_tool_registry()
    generator = WorkflowGenerator(registry)
    layer = LayerDescriptor(
        id="f",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )
    workflow = generator.generate(
        "对断层做2km缓冲", project_id="project_001", selected_layers=[layer]
    ).definition
    search = ExistingWorkflowSearch([workflow])
    matches = search.search("断层缓冲", project_id="project_001", tool_sequence=["vector.buffer"])
    assert matches and matches[0].workflow.workflow_id == workflow.workflow_id


def _vector_layers() -> list[LayerDescriptor]:
    return [
        LayerDescriptor(
            id="faults",
            project_id="project_001",
            layer_type="vector",
            geometry_type="LineString",
            crs="EPSG:3857",
            name="断层",
        ),
        LayerDescriptor(
            id="geology",
            project_id="project_001",
            layer_type="vector",
            geometry_type="Polygon",
            crs="EPSG:3857",
            name="地质单元",
        ),
    ]


def test_generator_supports_common_vector_overlay_operations() -> None:
    generator = WorkflowGenerator(build_gis_tool_registry())
    layers = _vector_layers()
    cases = (
        ("对两个图层求交", "vector.intersection"),
        ("合并两个图层", "vector.union"),
        ("计算差集", "vector.difference"),
    )
    for goal, tool in cases:
        draft = generator.generate(goal, project_id="project_001", selected_layers=layers)
        assert draft.validation.valid
        assert draft.definition.nodes[-1].tool_name == tool
        assert draft.definition.outputs[0].data_type == "AnyVector"


def test_generator_supports_attribute_and_raster_statistics_plans() -> None:
    registry = build_gis_tool_registry()
    generator = WorkflowGenerator(registry)
    attribute = generator.generate(
        "提取 Au > 100 的异常", project_id="project_001", selected_layers=_vector_layers()
    )
    assert attribute.validation.valid
    assert attribute.definition.nodes[-1].tool_name == "vector.select_by_attribute"
    assert attribute.definition.nodes[-1].params["expression"] == "au > 100"

    dem = LayerDescriptor(
        id="dem",
        project_id="project_001",
        layer_type="raster",
        geometry_type="DEM",
        name="DEM",
        crs="EPSG:3857",
        raster=RasterMetadata(
            width=100,
            height=100,
            dtype="float32",
            crs="EPSG:3857",
            resolution_x=30,
            resolution_y=30,
        ),
    )
    statistics = generator.generate(
        "计算栅格统计", project_id="project_001", selected_layers=[dem]
    )
    assert statistics.validation.valid
    assert statistics.definition.nodes[-1].tool_name == "raster.statistics"
    assert statistics.definition.outputs[0].data_type == "Table"


def test_generator_supports_new_raster_analysis_tools() -> None:
    generator = WorkflowGenerator(build_gis_tool_registry())
    raster_layers = [
        LayerDescriptor(
            id="dem",
            project_id="project_001",
            layer_type="raster",
            geometry_type="DEM",
            name="DEM",
            crs="EPSG:3857",
            raster=RasterMetadata(
                width=20,
                height=20,
                dtype="float32",
                crs="EPSG:3857",
                resolution_x=30,
                resolution_y=30,
            ),
        ),
        LayerDescriptor(
            id="geochem",
            project_id="project_001",
            layer_type="raster",
            geometry_type="Raster",
            name="地球化学异常",
            crs="EPSG:3857",
            raster=RasterMetadata(
                width=20,
                height=20,
                dtype="float32",
                crs="EPSG:3857",
                resolution_x=30,
                resolution_y=30,
            ),
        ),
    ]
    zones = LayerDescriptor(
        id="licenses",
        project_id="project_001",
        layer_type="vector",
        geometry_type="Polygon",
        name="矿权区",
        crs="EPSG:3857",
    )
    hillshade = generator.generate(
        "生成 DEM 地形晕渲", project_id="project_001", selected_layers=raster_layers[:1]
    )
    assert hillshade.validation.valid
    assert hillshade.definition.nodes[-1].tool_name == "raster.hillshade"

    zonal = generator.generate(
        "对矿权区做分区统计",
        project_id="project_001",
        selected_layers=[raster_layers[0], zones],
    )
    assert zonal.validation.valid
    assert zonal.definition.nodes[-1].tool_name == "raster.zonal_statistics"
    assert zonal.definition.outputs[0].data_type == "AnyVector"

    overlay = generator.generate(
        "对 DEM 和地球化学异常进行综合评价",
        project_id="project_001",
        selected_layers=raster_layers,
    )
    assert overlay.validation.valid
    assert overlay.definition.nodes[-1].tool_name == "raster.weighted_overlay"
    assert overlay.definition.nodes[-1].params["weights"] == [0.5, 0.5]


def test_selected_layer_ids_are_resolved_to_governed_descriptors() -> None:
    resolved = resolve_selected_layer_descriptors("project_001", ["fault-f1", "unknown"])
    assert [item["id"] for item in resolved] == ["fault-f1"]
    assert resolved[0]["project_id"] == "project_001"
    assert resolved[0]["layer_type"] == "vector"
    assert resolved[0]["geometry_type"] == "LineString"


def test_generator_builds_second_batch_raster_workflows() -> None:
    registry = build_gis_tool_registry()
    generator = WorkflowGenerator(registry)
    template = LayerDescriptor(
        id="grid",
        project_id="project_001",
        layer_type="raster",
        geometry_type="Raster",
        crs="EPSG:3857",
        raster=RasterMetadata(
            width=10,
            height=10,
            dtype="float32",
            crs="EPSG:3857",
            resolution_x=10,
            resolution_y=10,
        ),
    )
    polygons = LayerDescriptor(
        id="polygons",
        project_id="project_001",
        layer_type="vector",
        geometry_type="Polygon",
        crs="EPSG:3857",
    )
    points = LayerDescriptor(
        id="samples",
        project_id="project_001",
        layer_type="vector",
        geometry_type="Point",
        crs="EPSG:3857",
    )
    rasterize = generator.generate(
        "将矿体栅格化", project_id="project_001", selected_layers=[polygons, template]
    )
    assert rasterize.validation.valid
    assert rasterize.definition.nodes[-1].tool_name == "raster.rasterize_vector"
    idw = generator.generate(
        "使用字段=Au 做反距离权重插值", project_id="project_001", selected_layers=[points, template]
    )
    assert idw.validation.valid
    assert idw.definition.nodes[-1].tool_name == "raster.idw_interpolation"


def test_generator_uses_editable_domain_templates() -> None:
    generator = WorkflowGenerator(build_gis_tool_registry())
    layers = [
        LayerDescriptor(
            id="dem",
            project_id="project_001",
            layer_type="raster",
            geometry_type="DEM",
            crs="EPSG:3857",
            raster=RasterMetadata(
                width=10,
                height=10,
                dtype="float32",
                crs="EPSG:3857",
                resolution_x=10,
                resolution_y=10,
            ),
        ),
        LayerDescriptor(
            id="rainfall",
            project_id="project_001",
            layer_type="raster",
            geometry_type="Raster",
            crs="EPSG:3857",
            raster=RasterMetadata(
                width=10,
                height=10,
                dtype="float32",
                crs="EPSG:3857",
                resolution_x=10,
                resolution_y=10,
            ),
        ),
    ]
    hazard = generator.generate(
        "生成地质灾害易发性评价",
        project_id="project_001",
        selected_layers=layers,
    )
    assert hazard.validation.valid
    assert hazard.definition.source_type == "template"
    assert [node.tool_name for node in hazard.definition.nodes] == [
        "raster.slope",
        "raster.weighted_overlay",
    ]
    assert hazard.definition.metadata["template_id"] == "gis.hazard_susceptibility.v1"
    prospectivity = generator.generate(
        "生成找矿远景评价",
        project_id="project_001",
        selected_layers=layers,
    )
    assert prospectivity.validation.valid
    assert prospectivity.definition.metadata["template_id"] == "gis.prospectivity.v1"
