from pydantic import ValidationError

from app.workflow.schemas import (
    NodeInputBinding,
    WorkflowDefinition,
    WorkflowNode,
    WorkflowOutput,
)


def test_workflow_schema_keeps_explicit_ports_and_bindings() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_1",
        project_id="project_001",
        name="断层缓冲",
        nodes=[
            WorkflowNode(
                id="buffer",
                tool_name="vector.buffer",
                inputs={"input": {"layer_id": "faults"}},
                params={"distance": 2000, "distance_unit": "m"},
            )
        ],
        outputs=[
            WorkflowOutput(
                name="result",
                data_type="Polygon",
                source_node_id="buffer",
                source_port="output",
            )
        ],
    )
    assert workflow.nodes[0].inputs["input"].layer_id == "faults"
    assert workflow.outputs[0].source_port == "output"


def test_binding_wraps_literal_and_rejects_incomplete_reference() -> None:
    assert NodeInputBinding.model_validate("layer_1").value == "layer_1"
    try:
        NodeInputBinding.model_validate({"source_node_id": "a"})
    except ValidationError as exc:
        assert "source_port" in str(exc)
    else:
        raise AssertionError("incomplete binding should fail")
