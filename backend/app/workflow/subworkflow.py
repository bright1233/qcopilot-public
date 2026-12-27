"""Composition helpers for published workflows used as workflow nodes.

The editor exposes a saved workflow as a ``subworkflow`` node.  The runtime
executes one ordinary DAG, so composite nodes are expanded before validation
and execution.  Expansion is deliberately deterministic: child node ids are
prefixed with their parent node id and boundary ports are resolved from the
child workflow's declared inputs/outputs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.workflow.schemas import (
    NodeInputBinding,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
)


class SubworkflowResolutionError(ValueError):
    """Raised when a workflow dependency cannot be safely composed."""

    def __init__(self, code: str, message: str, *, workflow_id: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.workflow_id = workflow_id


WorkflowLoader = Callable[[str, int | None], WorkflowDefinition | None]


@dataclass
class _Expanded:
    nodes: list[WorkflowNode] = field(default_factory=list)
    edges: list[WorkflowEdge] = field(default_factory=list)
    # workflow input name -> concrete child node/port locations
    input_sites: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    # workflow output name -> concrete node/port
    outputs: dict[str, tuple[str, str]] = field(default_factory=dict)


def _workflow_input_name(binding: NodeInputBinding) -> str | None:
    value: Any = binding.value
    if isinstance(value, dict):
        name = value.get("$workflow_input")
        return str(name) if name else None
    if isinstance(value, str) and value.startswith("workflow_input:"):
        return value.split(":", 1)[1] or None
    return None


def _prefixed_id(prefix: str, node_id: str) -> str:
    return f"{prefix}{node_id}" if prefix else node_id


def expand_workflow(
    definition: WorkflowDefinition,
    loader: WorkflowLoader,
    *,
    max_depth: int = 8,
) -> WorkflowDefinition:
    """Return a flattened executable definition.

    A child workflow declares input sites by binding a node input to
    ``{"$workflow_input": "name"}`` (or ``workflow_input:name``).  Parent
    edges targeting a subworkflow input are connected to all matching sites.
    Child outputs are resolved through ``WorkflowOutput`` declarations.
    """

    def expand_container(
        current: WorkflowDefinition,
        prefix: str,
        stack: tuple[str, ...],
        depth: int,
    ) -> _Expanded:
        if depth > max_depth:
            raise SubworkflowResolutionError(
                "SUBWORKFLOW_DEPTH_EXCEEDED",
                f"子工作流嵌套超过最大深度 {max_depth}",
                workflow_id=current.workflow_id,
            )
        if current.workflow_id in stack:
            cycle = " -> ".join((*stack, current.workflow_id))
            raise SubworkflowResolutionError(
                "SUBWORKFLOW_CYCLE",
                f"检测到子工作流循环引用：{cycle}",
                workflow_id=current.workflow_id,
            )
        next_stack = (*stack, current.workflow_id)
        result = _Expanded()
        composite_boundaries: dict[str, _Expanded] = {}

        for node in current.nodes:
            node_id = _prefixed_id(prefix, node.id)
            if node.node_type != "subworkflow":
                clone = node.model_copy(deep=True, update={"id": node_id})
                result.nodes.append(clone)
                for port, raw_binding in clone.inputs.items():
                    binding = NodeInputBinding.model_validate(raw_binding)
                    input_name = _workflow_input_name(binding)
                    if input_name:
                        result.input_sites.setdefault(input_name, []).append((clone.id, port))
                continue

            workflow_id = node.workflow_id
            if not workflow_id:
                # The schema permits legacy data to carry the id in tool_name.
                workflow_id = node.tool_name.removeprefix("workflow:") or None
            if not workflow_id:
                raise SubworkflowResolutionError(
                    "SUBWORKFLOW_ID_REQUIRED", f"子工作流节点 {node.id} 缺少 workflow_id"
                )
            child = loader(workflow_id, node.workflow_version)
            if child is None:
                raise SubworkflowResolutionError(
                    "SUBWORKFLOW_NOT_FOUND",
                    f"子工作流不存在或未发布：{workflow_id}",
                    workflow_id=workflow_id,
                )
            if (
                child.project_id != current.project_id
                and str(child.metadata.get("visibility", "private")) != "public"
            ):
                raise SubworkflowResolutionError(
                    "SUBWORKFLOW_PROJECT_FORBIDDEN",
                    f"子工作流不属于当前项目且未公开：{workflow_id}",
                    workflow_id=workflow_id,
                )
            child_prefix = f"{node_id}__"
            child_expanded = expand_container(child, child_prefix, next_stack, depth + 1)
            result.nodes.extend(child_expanded.nodes)
            result.edges.extend(child_expanded.edges)
            # A composite node may be configured from the node inspector
            # instead of an edge.  Copy those direct bindings to each child
            # input site before the parent DAG is flattened.
            for port, raw_binding in node.inputs.items():
                for child_node_id, child_port in child_expanded.input_sites.get(port, []):
                    child_node = next(
                        (item for item in result.nodes if item.id == child_node_id), None
                    )
                    if child_node is not None:
                        child_node.inputs[child_port] = NodeInputBinding.model_validate(raw_binding)
            for name, sites in child_expanded.input_sites.items():
                result.input_sites.setdefault(f"{node.id}.{name}", []).extend(sites)
            composite_boundaries[node.id] = child_expanded

        def map_source(source_node_id: str, source_port: str) -> tuple[str, str] | None:
            boundary = composite_boundaries.get(source_node_id)
            if boundary is None:
                return _prefixed_id(prefix, source_node_id), source_port
            return boundary.outputs.get(source_port)

        def map_target(target_node_id: str, target_port: str) -> list[tuple[str, str]]:
            boundary = composite_boundaries.get(target_node_id)
            if boundary is None:
                return [(_prefixed_id(prefix, target_node_id), target_port)]
            # A parent edge targets the subworkflow's declared input name.
            return boundary.input_sites.get(target_port, [])

        for edge in current.edges:
            source = map_source(edge.source_node_id, edge.source_port)
            if source is None:
                raise SubworkflowResolutionError(
                    "SUBWORKFLOW_OUTPUT_NOT_FOUND",
                    f"子工作流输出端口不存在：{edge.source_node_id}.{edge.source_port}",
                )
            for target in map_target(edge.target_node_id, edge.target_port):
                result.edges.append(
                    edge.model_copy(
                        deep=True,
                        update={
                            "id": _prefixed_id(prefix, edge.id),
                            "source_node_id": source[0],
                            "source_port": source[1],
                            "target_node_id": target[0],
                            "target_port": target[1],
                        },
                    )
                )

        for output in current.outputs:
            source = map_source(output.source_node_id, output.source_port)
            if source is None:
                raise SubworkflowResolutionError(
                    "SUBWORKFLOW_OUTPUT_NOT_FOUND",
                    f"工作流输出端口不存在：{output.source_node_id}.{output.source_port}",
                )
            result.outputs[output.name] = source

        return result

    expanded = expand_container(definition, "", (), 0)
    # Boundary input sites are intentionally kept as explicit bindings until
    # parent edges are expanded.  At the top level they are valid only when a
    # caller supplies an input value; the regular validator reports missing
    # required ports as usual.
    input_sites = expanded.input_sites
    if input_sites:
        for name, sites in input_sites.items():
            if "." in name:
                continue
            for node_id, port in sites:
                node = next((item for item in expanded.nodes if item.id == node_id), None)
                if node is not None:
                    node.inputs[port] = NodeInputBinding(value={"$workflow_input": name})

    outputs = [
        output.model_copy(
            deep=True,
            update={"source_node_id": source[0], "source_port": source[1]},
        )
        for output in definition.outputs
        if (source := expanded.outputs.get(output.name)) is not None
    ]
    return definition.model_copy(
        deep=True,
        update={"nodes": expanded.nodes, "edges": expanded.edges, "outputs": outputs},
    )


__all__ = ["SubworkflowResolutionError", "expand_workflow"]
