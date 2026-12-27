"""Stable contracts shared by the algorithm catalog, workflow editor and Agent.

The runtime models in :mod:`app.workflow.schemas` are intentionally detailed
and execution-oriented.  This module exposes a smaller, versioned contract
that can be consumed by the UI and by planning clients without coupling them
to executor internals.
"""

from __future__ import annotations

from typing import Any, Literal

from jsonschema import Draft202012Validator, SchemaError
from pydantic import BaseModel, ConfigDict, Field

from app.workflow.schemas import GISToolDefinition, WorkflowDefinition

CONTRACT_VERSION: Literal["tool-contract-v1"] = "tool-contract-v1"


class PortContract(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    data_type: str
    required: bool = True
    multiple: bool = False
    description: str = ""
    geometry_types: list[str] = Field(default_factory=list)
    raster_types: list[str] = Field(default_factory=list)


class ToolSpec(BaseModel):
    """Public execution contract for a tool or GIS algorithm."""

    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["tool-contract-v1"] = CONTRACT_VERSION
    tool_name: str
    version: str
    label: str
    description: str
    category: str
    provider: str
    execution_backend: str
    resource_class: str
    input_ports: list[PortContract] = Field(default_factory=list)
    output_ports: list[PortContract] = Field(default_factory=list)
    parameter_schema: dict[str, Any] = Field(default_factory=dict)
    required_permissions: list[str] = Field(default_factory=list)
    risk_level: str
    side_effect_level: str
    idempotent: bool
    tags: list[str] = Field(default_factory=list)


class AlgorithmSpec(ToolSpec):
    """Catalog-facing contract with stable algorithm identity."""

    algorithm_id: str
    schema_fingerprint: str
    status: str
    enabled: bool
    catalog_domain: str
    catalog_subcategory: str


class WorkflowContract(BaseModel):
    """Versioned workflow shape used at the UI/Agent boundary."""

    model_config = ConfigDict(extra="forbid")

    contract_version: Literal["tool-contract-v1"] = CONTRACT_VERSION
    workflow_id: str
    version: int
    name: str
    description: str = ""
    project_id: str
    source_type: str
    inputs: list[dict[str, Any]] = Field(default_factory=list)
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]] = Field(default_factory=list)
    outputs: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


def validate_parameter_schema(schema: dict[str, Any]) -> list[str]:
    """Return contract errors for an algorithm parameter schema."""

    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        return [f"参数 Schema 无效：{exc.message}"]
    return []


def validate_parameters(schema: dict[str, Any], values: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate runtime parameters with the same JSON Schema used by the UI."""

    schema_errors = validate_parameter_schema(schema)
    if schema_errors:
        return [{"keyword": "schema", "path": [], "message": item} for item in schema_errors]
    validator = Draft202012Validator(schema)
    errors: list[dict[str, Any]] = []
    for error in sorted(validator.iter_errors(values), key=lambda item: list(item.absolute_path)):
        errors.append(
            {
                "keyword": str(error.validator),
                "path": [str(item) for item in error.absolute_path],
                "message": error.message,
            }
        )
    return errors


def _port_contract(port: Any) -> PortContract:
    return PortContract(
        name=port.name,
        data_type=port.data_type,
        required=port.required,
        multiple=port.multiple,
        description=port.description,
        geometry_types=list(port.geometry_types),
        raster_types=list(port.raster_types),
    )


def build_tool_spec(definition: GISToolDefinition) -> ToolSpec:
    return ToolSpec(
        tool_name=definition.name,
        version=definition.version,
        label=definition.label,
        description=definition.description,
        category=definition.category,
        provider=definition.provider,
        execution_backend=definition.execution_backend,
        resource_class=definition.resource_class,
        input_ports=[_port_contract(item) for item in definition.input_ports],
        output_ports=[_port_contract(item) for item in definition.output_ports],
        parameter_schema=dict(definition.parameter_schema),
        required_permissions=list(definition.required_permissions),
        risk_level=definition.risk_level,
        side_effect_level=definition.side_effect_level,
        idempotent=definition.idempotent,
        tags=list(definition.tags),
    )


def build_algorithm_spec(record: dict[str, Any]) -> AlgorithmSpec:
    definition = GISToolDefinition.model_validate(record.get("definition") or {})
    tool = build_tool_spec(definition)
    return AlgorithmSpec(
        **tool.model_dump(),
        algorithm_id=str(record["id"]),
        schema_fingerprint=str(record.get("schema_fingerprint") or ""),
        status=str(record.get("status") or "draft"),
        enabled=bool(record.get("enabled", False)),
        catalog_domain=str(
            definition.catalog_domain or record.get("catalog_domain") or "空间分析"
        ),
        catalog_subcategory=str(
            definition.catalog_subcategory or record.get("catalog_subcategory") or "通用"
        ),
    )


def build_workflow_contract(workflow: WorkflowDefinition) -> WorkflowContract:
    return WorkflowContract(
        workflow_id=workflow.workflow_id,
        version=workflow.version,
        name=workflow.name,
        description=workflow.description,
        project_id=workflow.project_id,
        source_type=workflow.source_type,
        inputs=[item.model_dump(mode="json") for item in workflow.inputs],
        nodes=[item.model_dump(mode="json") for item in workflow.nodes],
        edges=[item.model_dump(mode="json") for item in workflow.edges],
        outputs=[item.model_dump(mode="json") for item in workflow.outputs],
        metadata=dict(workflow.metadata),
    )


__all__ = [
    "CONTRACT_VERSION",
    "AlgorithmSpec",
    "PortContract",
    "ToolSpec",
    "WorkflowContract",
    "build_algorithm_spec",
    "build_tool_spec",
    "build_workflow_contract",
    "validate_parameter_schema",
    "validate_parameters",
]
