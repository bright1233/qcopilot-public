"""Helpers for first-class workflow data source nodes.

Data nodes are graph inputs, not GIS algorithms.  They expose the governed
project layer as a typed ``output`` port and are resolved to the worker's
catalog at execution time.  Keeping the contract in one module lets the
validator and compiler treat data nodes exactly like normal typed nodes
without registering one algorithm per project layer.
"""

from __future__ import annotations

from typing import Any

from app.workflow.registry import GISToolRegistry
from app.workflow.schemas import (
    ArtifactRef,
    GISToolDefinition,
    ToolExecutionResult,
    ToolPort,
    WorkflowNode,
)


def data_ref(node: WorkflowNode) -> dict[str, Any]:
    """Return the durable data reference carried by a data node."""

    value = dict(node.data_ref or {})
    if not value:
        value = dict((node.metadata or {}).get("data_ref") or {})
    if not value:
        value = dict((node.params or {}).get("data_ref") or {})
    if not value and node.tool_name.startswith("data:"):
        value = {"layer_id": node.tool_name.split(":", 1)[1]}
    return value


def data_layer_id(node: WorkflowNode) -> str | None:
    value = data_ref(node).get("layer_id") or data_ref(node).get("id")
    return str(value) if value else None


def data_output_type(node: WorkflowNode) -> str:
    ref = data_ref(node)
    layer_type = str(ref.get("layer_type") or ref.get("type") or "vector").lower()
    if layer_type == "raster":
        return "RasterLayer"
    geometry = str(ref.get("geometry_type") or "").lower()
    if "point" in geometry:
        return "Point"
    if "line" in geometry:
        return "LineString"
    if "polygon" in geometry:
        return "Polygon"
    return "AnyVector"


def data_tool_definition(node: WorkflowNode) -> GISToolDefinition:
    """Build a synthetic typed contract for a data node."""

    return GISToolDefinition(
        name=node.tool_name,
        version=node.tool_version,
        label=node.label or "数据输入",
        description="项目图层数据输入节点",
        category="data",
        catalog_domain="数据输入",
        catalog_subcategory="项目图层",
        input_ports=[],
        output_ports=[
            ToolPort(
                name="output",
                data_type=data_output_type(node),
                required=True,
                description="项目图层数据",
            )
        ],
        parameter_schema={"type": "object", "properties": {}},
        execution_backend="governed-layer",
        resource_class="io_heavy",
        required_permissions=[],
        handler="data",
    )


def resolve_definition(node: WorkflowNode, registry: GISToolRegistry) -> GISToolDefinition:
    if node.node_type == "data":
        return data_tool_definition(node)
    return registry.get(node.tool_name, node.tool_version)


def build_data_execution_result(node: WorkflowNode) -> ToolExecutionResult:
    ref = data_ref(node)
    layer_id = data_layer_id(node)
    if not layer_id:
        raise ValueError(f"data node is missing layer reference: {node.id}")
    artifact_type = str(ref.get("layer_type") or ref.get("type") or "vector")
    return ToolExecutionResult(
        outputs={
            "output": ArtifactRef(
                id=layer_id,
                artifact_type=artifact_type,
                format=str(ref.get("format") or "postgis"),
                storage_uri=str(ref.get("storage_uri") or f"layer://{layer_id}"),
                layer_id=layer_id,
                crs=ref.get("crs"),
                geometry_type=ref.get("geometry_type"),
                bbox=ref.get("bbox"),
                metadata={"source": "project-layer", "data_ref": ref},
            )
        },
        provenance={"source": "project-layer", "layer_id": layer_id},
    )
