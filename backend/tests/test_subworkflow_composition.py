from app.workflow.compiler import WorkflowCompiler
from app.workflow.registry import build_gis_tool_registry
from app.workflow.schemas import (
    LayerDescriptor,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowInput,
    WorkflowNode,
    WorkflowOutput,
)
from app.workflow.subworkflow import SubworkflowResolutionError, expand_workflow
from app.workflow.validators import ValidationContext, WorkflowValidator


def _child() -> WorkflowDefinition:
    return WorkflowDefinition(
        workflow_id="wf_child",
        version=1,
        name="缓冲子流程",
        project_id="project_001",
        inputs=[WorkflowInput(name="input", data_type="AnyVector")],
        nodes=[
            WorkflowNode(
                id="buffer",
                tool_name="vector.buffer",
                inputs={"input": {"value": {"$workflow_input": "input"}}},
                params={"distance": 10},
            )
        ],
        outputs=[
            WorkflowOutput(
                name="output",
                data_type="AnyVector",
                source_node_id="buffer",
                source_port="output",
            )
        ],
    )


def test_published_workflow_node_is_flattened_and_edges_are_preserved() -> None:
    child = _child()
    parent = WorkflowDefinition(
        workflow_id="wf_parent",
        name="组合流程",
        project_id="project_001",
        nodes=[
            WorkflowNode(
                id="source",
                tool_name="vector.buffer",
                inputs={"input": {"layer_id": "roads"}, "distance": 1},
                params={"distance": 1},
            ),
            WorkflowNode(
                id="model",
                node_type="subworkflow",
                tool_name="workflow:wf_child",
                workflow_id="wf_child",
            ),
        ],
        edges=[
            WorkflowEdge(
                id="edge_1",
                source_node_id="source",
                source_port="output",
                target_node_id="model",
                target_port="input",
            )
        ],
        outputs=[
            WorkflowOutput(
                name="result",
                data_type="AnyVector",
                source_node_id="model",
                source_port="output",
            )
        ],
    )
    expanded = expand_workflow(
        parent,
        lambda workflow_id, _version: child
        if workflow_id == child.workflow_id
        else None,
    )
    assert [node.id for node in expanded.nodes] == ["source", "model__buffer"]
    assert expanded.edges[0].target_node_id == "model__buffer"
    assert expanded.outputs[0].source_node_id == "model__buffer"

    layer = LayerDescriptor(
        id="roads",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )
    validator = WorkflowValidator(
        build_gis_tool_registry(),
        lambda workflow_id, _version: child if workflow_id == child.workflow_id else None,
    )
    result = validator.validate(
        parent,
        ValidationContext(project_id="project_001", layers={"roads": layer}),
    )
    assert result.valid

    compiled = WorkflowCompiler(build_gis_tool_registry(), validator).compile(
        parent,
        ValidationContext(project_id="project_001", layers={"roads": layer}),
    )
    child_node = next(item for item in compiled.nodes if item.node.id == "model__buffer")
    assert any(binding.source_node_id == "source" for binding in child_node.bindings)


def test_subworkflow_cycle_is_rejected() -> None:
    first = WorkflowDefinition(
        workflow_id="wf_a",
        name="A",
        project_id="project_001",
        nodes=[
            WorkflowNode(
                id="b",
                node_type="subworkflow",
                tool_name="workflow:wf_b",
                workflow_id="wf_b",
            )
        ],
    )
    second = WorkflowDefinition(
        workflow_id="wf_b",
        name="B",
        project_id="project_001",
        nodes=[
            WorkflowNode(
                id="a",
                node_type="subworkflow",
                tool_name="workflow:wf_a",
                workflow_id="wf_a",
            )
        ],
    )

    def loader(workflow_id: str, _version: int | None) -> WorkflowDefinition | None:
        return {"wf_a": first, "wf_b": second}.get(workflow_id)

    try:
        expand_workflow(first, loader)
    except SubworkflowResolutionError as exc:
        assert exc.code == "SUBWORKFLOW_CYCLE"
    else:
        raise AssertionError("expected a subworkflow cycle error")
