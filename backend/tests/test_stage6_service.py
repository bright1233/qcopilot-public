import asyncio

import geopandas as gpd
from shapely.geometry import LineString

from app.tools.executor import ToolExecutor
from app.tools.registry import build_default_registry
from app.tools.schemas import ToolContext
from app.workflow.service import WorkflowService


def test_real_agent_workflow_generate_is_structured_and_execute_is_confirmed() -> None:
    executor = ToolExecutor(build_default_registry())
    layer = {
        "id": "faults",
        "project_id": "project_001",
        "layer_type": "vector",
        "geometry_type": "LineString",
        "crs": "EPSG:4326",
    }
    context = ToolContext(
        task_id="task_wf",
        project_id="project_001",
        permissions=["workflow.write", "workflow.execute"],
    )
    generated = asyncio.run(
        executor.execute(
            "workflow.generate",
            {"message": "对断层做2km缓冲", "selected_layers": [layer]},
            context,
            mode="workflow",
        )
    )
    assert generated.success
    assert generated.data["workflow"]["nodes"]
    assert generated.data["requires_confirmation"] is True
    assert "planning_audit_id" in generated.data
    waiting = asyncio.run(
        executor.execute(
            "workflow.execute",
            {"workflow": generated.data["workflow"]},
            context,
            mode="workflow",
        )
    )
    assert not waiting.success
    assert waiting.error and waiting.error.code == "TOOL_CONFIRMATION_REQUIRED"


def test_confirmed_service_execution_creates_result_layer() -> None:
    service = WorkflowService()
    frame = gpd.GeoDataFrame({"id": [1]}, geometry=[LineString([(0, 0), (10, 0)])], crs="EPSG:3857")
    descriptor = {
        "id": "faults",
        "project_id": "project_001",
        "layer_type": "vector",
        "geometry_type": "LineString",
        "crs": "EPSG:3857",
    }
    from app.workflow.schemas import LayerDescriptor

    layer = LayerDescriptor.model_validate(descriptor)
    service.vector_data.put("faults", frame)
    draft = service.generate("对断层做2km缓冲", project_id="project_001", selected_layers=[layer])
    assert draft.validation.valid
    run = asyncio.run(
        service.execute(
            draft.definition,
            project_id="project_001",
            layers=[layer],
            confirmed=True,
        )
    )
    assert run.status == "completed"
    assert run.artifacts
    assert run.layers and any(item.metadata["source"] == "workflow" for item in run.layers)


def test_service_rejects_workflow_project_context_mismatch() -> None:
    service = WorkflowService()
    from app.workflow.schemas import LayerDescriptor

    layer = LayerDescriptor(
        id="faults",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )
    draft = service.generate("对断层做2km缓冲", project_id="project_001", selected_layers=[layer])

    try:
        asyncio.run(service.execute(draft.definition, project_id="project_002", confirmed=True))
    except ValueError as error:
        assert "project context mismatch" in str(error)
    else:
        raise AssertionError("workflow execution must reject a mismatched project context")
