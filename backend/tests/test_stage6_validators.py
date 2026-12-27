from app.workflow.registry import build_gis_tool_registry
from app.workflow.schemas import (
    LayerDescriptor,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
    WorkflowOutput,
)
from app.workflow.validators import ValidationContext, WorkflowValidator


def _layer(crs: str = "EPSG:4326") -> LayerDescriptor:
    return LayerDescriptor(
        id="faults",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs=crs,
    )


def test_validator_rejects_unknown_tool_and_cycle() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_bad",
        project_id="project_001",
        name="bad",
        nodes=[
            WorkflowNode(id="a", tool_name="python.execute"),
            WorkflowNode(
                id="b",
                tool_name="vector.buffer",
                inputs={"input": {"layer_id": "faults"}, "distance": 1},
                params={"distance": 1},
            ),
        ],
        edges=[
            WorkflowEdge(
                id="e1",
                source_node_id="a",
                source_port="output",
                target_node_id="b",
                target_port="input",
            ),
            WorkflowEdge(
                id="e2",
                source_node_id="b",
                source_port="output",
                target_node_id="a",
                target_port="input",
            ),
        ],
    )
    result = WorkflowValidator(build_gis_tool_registry()).validate(
        workflow,
        ValidationContext(project_id="project_001", layers={"faults": _layer()}),
    )
    codes = {issue.code for issue in result.issues}
    assert not result.valid
    assert {"TOOL_NOT_REGISTERED", "DAG_CYCLE"}.issubset(codes)


def test_validator_blocks_geographic_meter_buffer_and_cross_project() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_buffer",
        project_id="project_001",
        name="buffer",
        source_type="ai_generated",
        nodes=[
            WorkflowNode(
                id="buffer",
                tool_name="vector.buffer",
                inputs={"input": {"layer_id": "faults"}},
                params={"distance": 2000, "distance_unit": "m"},
            )
        ],
    )
    foreign = _layer().model_copy(update={"project_id": "project_002"})
    result = WorkflowValidator(build_gis_tool_registry()).validate(
        workflow,
        ValidationContext(project_id="project_001", layers={"faults": foreign}),
    )
    codes = {issue.code for issue in result.issues}
    assert "CRS_REPROJECT_REQUIRED" in codes
    assert "CROSS_PROJECT_INPUT" in codes


def test_validator_rejects_ambiguous_field_and_missing_permission() -> None:
    layer = _layer("EPSG:3857").model_copy(
        update={"fields": {"au_ppb": "float", "au_ppm": "float"}}
    )
    workflow = WorkflowDefinition(
        workflow_id="wf_field",
        project_id="project_001",
        name="field",
        nodes=[
            WorkflowNode(
                id="dissolve",
                tool_name="vector.dissolve",
                inputs={"input": {"layer_id": "faults"}},
                params={"by_field": "au"},
            )
        ],
    )
    result = WorkflowValidator(build_gis_tool_registry()).validate(
        workflow,
        ValidationContext(project_id="project_001", layers={"faults": layer}, permissions=set()),
    )
    codes = {issue.code for issue in result.issues}
    assert "FIELD_AMBIGUOUS" in codes
    assert "PERMISSION_DENIED" in codes


def test_validator_rejects_duplicate_and_unknown_workflow_outputs() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_outputs",
        project_id="project_001",
        name="outputs",
        nodes=[
            WorkflowNode(
                id="buffer",
                tool_name="vector.buffer",
                inputs={"input": {"layer_id": "faults"}},
                params={"distance": 10, "distance_unit": "m"},
            )
        ],
        outputs=[
            WorkflowOutput(
                name="result",
                data_type="AnyVector",
                source_node_id="buffer",
                source_port="output",
            ),
            WorkflowOutput(
                name="result",
                data_type="AnyVector",
                source_node_id="buffer",
                source_port="missing",
            ),
        ],
    )
    result = WorkflowValidator(build_gis_tool_registry()).validate(
        workflow,
        ValidationContext(project_id="project_001", layers={"faults": _layer("EPSG:3857")} ),
    )
    codes = {issue.code for issue in result.issues}
    assert {"DUPLICATE_OUTPUT_NAME", "OUTPUT_PORT_NOT_FOUND"}.issubset(codes)
