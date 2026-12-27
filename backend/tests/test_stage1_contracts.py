from app.workflow.contracts import (
    CONTRACT_VERSION,
    build_tool_spec,
    build_workflow_contract,
    validate_parameter_schema,
    validate_parameters,
)
from app.workflow.registry import build_gis_tool_registry
from app.workflow.schemas import GISToolDefinition, ToolPort, WorkflowDefinition, WorkflowNode
from app.workflow.validators import ParameterValidator


def test_tool_contract_is_stable_and_ui_safe() -> None:
    definition = build_gis_tool_registry().get("vector.buffer")

    contract = build_tool_spec(definition)

    assert contract.contract_version == CONTRACT_VERSION
    assert contract.tool_name == "vector.buffer"
    assert contract.input_ports[0].data_type == "AnyVector"
    assert contract.parameter_schema["properties"]["distance"]["type"] == "number"
    assert "handler" not in contract.model_dump()


def test_workflow_contract_preserves_dag_shape() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_contract",
        project_id="project_001",
        name="缓冲分析",
        nodes=[WorkflowNode(id="buffer", tool_name="vector.buffer")],
    )

    contract = build_workflow_contract(workflow)

    assert contract.contract_version == CONTRACT_VERSION
    assert contract.nodes[0]["tool_name"] == "vector.buffer"
    assert contract.project_id == "project_001"


def test_json_schema_validation_supports_nested_parameters() -> None:
    schema = {
        "type": "object",
        "required": ["weights"],
        "properties": {
            "weights": {
                "type": "array",
                "minItems": 2,
                "items": {"type": "number", "minimum": 0},
            }
        },
    }

    assert validate_parameter_schema(schema) == []
    errors = validate_parameters(schema, {"weights": [1, -1]})
    assert errors and errors[0]["keyword"] == "minimum"


def test_parameter_validator_uses_the_shared_json_schema_contract() -> None:
    definition = GISToolDefinition(
        name="test.nested",
        version="v1",
        label="嵌套参数",
        description="测试",
        category="vector",
        input_ports=[],
        output_ports=[ToolPort(name="output", data_type="Artifact", required=False)],
        parameter_schema={
            "type": "object",
            "required": ["options"],
            "properties": {
                "options": {
                    "type": "object",
                    "required": ["mode"],
                    "properties": {"mode": {"type": "string", "enum": ["fast", "safe"]}},
                }
            },
        },
        execution_backend="test",
        handler="test.handler",
    )
    node = WorkflowNode(id="n1", tool_name="test.nested", params={"options": {"mode": "bad"}})

    issues = ParameterValidator().validate(node, definition)

    assert any(issue.code == "PARAM_ENUM" for issue in issues)
