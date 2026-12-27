import asyncio

from app.workflow.planning import WorkflowPlanIR, WorkflowPlanningService, WorkflowPlanStep
from app.workflow.schemas import LayerDescriptor, RasterMetadata
from app.workflow.service import WorkflowService


def _dem(project_id: str = "project_001") -> LayerDescriptor:
    return LayerDescriptor(
        id="dem-01",
        project_id=project_id,
        name="DEM",
        layer_type="raster",
        geometry_type="DEM",
        crs="EPSG:3857",
        raster=RasterMetadata(
            width=100,
            height=100,
            dtype="float32",
            resolution_x=30,
            resolution_y=30,
            crs="EPSG:3857",
        ),
        storage_uri="s3://private-bucket/dem.tif",
        metadata={"feature_endpoint": "https://internal.example/layers/dem"},
    )


def _mask(project_id: str = "project_001") -> LayerDescriptor:
    return LayerDescriptor(
        id="mask-01",
        project_id=project_id,
        name="研究区",
        layer_type="vector",
        geometry_type="Polygon",
        crs="EPSG:3857",
    )


def test_planner_reuses_only_published_workflow_as_editable_copy() -> None:
    service = WorkflowService()
    layer = _dem()
    original = service.generator.generate(
        "计算坡度", project_id=layer.project_id, selected_layers=[layer]
    ).definition
    service.save(original)
    assert service.publish(original.workflow_id) is not None

    result = asyncio.run(
        service.plan("计算坡度", project_id=layer.project_id, selected_layers=[layer])
    )

    assert result.status == "ready"
    assert result.source == "reused"
    assert result.selected_workflow_id == original.workflow_id
    assert result.workflow is not None
    assert result.workflow.workflow_id != original.workflow_id
    assert result.workflow.metadata["source_workflow_id"] == original.workflow_id


def test_relevant_published_workflow_with_missing_layers_stays_reuse_first() -> None:
    service = WorkflowService()
    original = service.generator.generate(
        "计算坡度", project_id="project_001", selected_layers=[_dem()]
    ).definition
    service.save(original)
    assert service.publish(original.workflow_id) is not None

    result = asyncio.run(service.plan("计算坡度", project_id="project_001"))

    assert result.status == "needs_input"
    assert result.source == "reused"
    assert result.selected_workflow_id == original.workflow_id
    assert result.workflow is not None


def test_planner_includes_published_public_templates_for_project_requests() -> None:
    service = WorkflowService()
    template = service.generator.generate(
        "计算坡度", project_id="public", selected_layers=[_dem("public")]
    ).definition
    service.save(template)
    assert service.publish(template.workflow_id) is not None

    result = asyncio.run(
        service.plan("计算坡度", project_id="project_001", selected_layers=[_dem()])
    )

    assert result.status == "ready"
    assert result.source == "reused"
    assert result.selected_workflow_id == template.workflow_id


def test_planner_generates_registry_grounded_dag_when_no_published_match() -> None:
    service = WorkflowService()
    layer = _dem()

    result = asyncio.run(
        service.plan("计算坡度", project_id=layer.project_id, selected_layers=[layer])
    )

    assert result.status == "ready"
    assert result.source == "generated"
    assert result.workflow is not None
    assert result.planning_engine == "registry_fallback"
    assert all(
        service.registry.get(node.tool_name, node.tool_version) for node in result.workflow.nodes
    )


def test_planner_fallback_keeps_composite_goal_as_a_real_dag() -> None:
    service = WorkflowService()
    layers = [_dem(), _mask()]

    result = asyncio.run(
        service.plan("先裁剪 DEM，再计算坡度", project_id="project_001", selected_layers=layers)
    )

    assert result.workflow is not None
    assert [node.tool_name for node in result.workflow.nodes] == [
        "raster.clip",
        "raster.slope",
    ]
    assert len(result.workflow.edges) == 1
    assert result.validation is not None and result.validation.valid


def test_planner_does_not_reuse_template_that_misses_a_required_operation() -> None:
    service = WorkflowService()
    slope_only = service.generator.generate(
        "计算坡度", project_id="project_001", selected_layers=[_dem()]
    ).definition
    service.save(slope_only)
    assert service.publish(slope_only.workflow_id) is not None

    result = asyncio.run(
        service.plan(
            "先裁剪 DEM，再计算坡度",
            project_id="project_001",
            selected_layers=[_dem(), _mask()],
        )
    )

    assert result.source == "generated"
    assert result.workflow is not None
    assert [node.tool_name for node in result.workflow.nodes] == [
        "raster.clip",
        "raster.slope",
    ]


def test_preferred_partial_template_is_not_silently_replaced() -> None:
    service = WorkflowService()
    slope_only = service.generator.generate(
        "计算坡度", project_id="project_001", selected_layers=[_dem()]
    ).definition
    service.save(slope_only)
    assert service.publish(slope_only.workflow_id) is not None

    result = asyncio.run(
        service.plan(
            "先裁剪 DEM，再计算坡度",
            project_id="project_001",
            selected_layers=[_dem(), _mask()],
            preferred_workflow_id=slope_only.workflow_id,
        )
    )

    assert result.status == "unsupported"
    assert result.source == "reused"
    assert result.selected_workflow_id == slope_only.workflow_id
    assert any("clip" in item for item in result.missing_inputs)


class _ConfiguredProvider:
    is_configured = True


class _FakeGateway:
    providers = {"qwen": _ConfiguredProvider()}

    async def structured(self, request, schema):
        assert schema is WorkflowPlanIR
        return WorkflowPlanIR(
            summary="模型规划的坡度分析",
            steps=[
                WorkflowPlanStep(
                    id="slope",
                    tool_name="raster.slope",
                    inputs={"dem": "layer:dem-01"},
                    params={"unit": "degree"},
                )
            ],
            outputs=["step:slope.output"],
        )


class _RepairingGateway:
    providers = {"qwen": _ConfiguredProvider()}

    def __init__(self) -> None:
        self.requests = []

    async def structured(self, request, schema):
        self.requests.append(request)
        assert schema is WorkflowPlanIR
        if len(self.requests) == 1:
            # The output port is intentionally malformed.  The planner must
            # feed the validator error back once instead of accepting it.
            return WorkflowPlanIR(
                steps=[
                    WorkflowPlanStep(
                        id="slope",
                        tool_name="raster.slope",
                        inputs={"dem": "layer:dem-01"},
                    )
                ],
                outputs=["step:slope.not_a_port"],
            )
        return WorkflowPlanIR(
            steps=[
                WorkflowPlanStep(
                    id="slope",
                    tool_name="raster.slope",
                    inputs={"dem": "layer:dem-01"},
                )
            ],
            outputs=["step:slope.output"],
        )


class _AlwaysInvalidGateway:
    providers = {"qwen": _ConfiguredProvider()}

    async def structured(self, request, schema):
        return WorkflowPlanIR(
            steps=[
                WorkflowPlanStep(
                    id="slope",
                    tool_name="raster.slope",
                    inputs={"dem": "layer:dem-01"},
                )
            ],
            outputs=["step:slope.not_a_port"],
        )


def test_planner_uses_structured_tool_catalog_path_when_provider_is_configured() -> None:
    service = WorkflowService()
    service.planner = WorkflowPlanningService(service, _FakeGateway())
    result = asyncio.run(
        service.plan("请计算 DEM 坡度", project_id="project_001", selected_layers=[_dem()])
    )
    assert result.status == "ready"
    assert result.planning_engine == "llm_tool_catalog"
    assert result.workflow is not None
    assert result.workflow.nodes[0].tool_name == "raster.slope"


def test_planner_uses_bounded_repair_and_redacts_runtime_layer_details() -> None:
    service = WorkflowService()
    gateway = _RepairingGateway()
    service.planner = WorkflowPlanningService(service, gateway)

    result = asyncio.run(
        service.plan("请计算 DEM 坡度", project_id="project_001", selected_layers=[_dem()])
    )

    assert result.status == "ready"
    assert result.repair_attempts == 1
    assert len(gateway.requests) == 2
    assert "not_a_port" in gateway.requests[1].messages[0].content
    assert "s3://private-bucket" not in gateway.requests[0].messages[1].content
    assert "feature_endpoint" not in gateway.requests[0].messages[1].content
    assert '"handler"' not in gateway.requests[0].messages[1].content


def test_planner_stops_after_two_repairs_and_keeps_execution_blocked() -> None:
    service = WorkflowService()
    service.planner = WorkflowPlanningService(service, _AlwaysInvalidGateway())

    result = asyncio.run(
        service.plan("请计算 DEM 坡度", project_id="project_001", selected_layers=[_dem()])
    )

    assert result.status == "unsupported"
    assert result.repair_attempts == 2
    assert result.workflow is None


class _AuditPersistence:
    def __init__(self) -> None:
        self.calls = []

    def list_definition_records(self, project_id=None, *, include_archived=False):
        return []

    def record_planning_audit(self, **payload):
        self.calls.append(payload)
        return payload["audit_id"]


def test_service_attaches_audit_id_when_durable_persistence_is_enabled() -> None:
    from app.workflow.service import WorkflowService

    persistence = _AuditPersistence()
    service = WorkflowService(persistence=persistence)
    result = asyncio.run(
        service.plan("计算 DEM 坡度", project_id="project_001", selected_layers=[_dem()])
    )

    assert result.planning_audit_id is not None
    assert len(persistence.calls) == 1
    assert persistence.calls[0]["selected_layer_ids"] == ["dem-01"]
