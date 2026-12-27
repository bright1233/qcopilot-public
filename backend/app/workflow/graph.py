from __future__ import annotations

import hashlib
from collections import defaultdict

from app.workflow.schemas import NodeInputBinding, WorkflowDefinition, WorkflowEdge


def is_disabled(metadata: dict[str, object] | None) -> bool:
    return bool((metadata or {}).get("disabled", False))


def materialize_executable_workflow(workflow: WorkflowDefinition) -> WorkflowDefinition:
    """Return an execution-only graph with disabled nodes and edges removed.

    A disabled node is treated as a transparent pass-through. Incoming and outgoing
    edges are bridged before the node is removed, while the persisted definition is
    left untouched so the editor can enable it again later.
    """

    disabled_ids = {node.id for node in workflow.nodes if is_disabled(node.metadata)}
    if not disabled_ids and not any(is_disabled(edge.metadata) for edge in workflow.edges):
        return workflow

    active_nodes = [node for node in workflow.nodes if node.id not in disabled_ids]
    if not active_nodes:
        raise ValueError("Workflow 至少需要一个已启用节点")

    edges = [edge for edge in workflow.edges if not is_disabled(edge.metadata)]
    original_edges = list(edges)
    for node_id in disabled_ids:
        incoming = [edge for edge in edges if edge.target_node_id == node_id]
        outgoing = [edge for edge in edges if edge.source_node_id == node_id]
        retained = [
            edge
            for edge in edges
            if edge.target_node_id != node_id and edge.source_node_id != node_id
        ]
        for source in incoming:
            for target in outgoing:
                if source.source_node_id == target.target_node_id:
                    continue
                digest = hashlib.sha1(
                    f"{source.id}:{node_id}:{target.id}".encode()
                ).hexdigest()[:18]
                retained.append(
                    WorkflowEdge(
                        id=f"bypass_{digest}",
                        source_node_id=source.source_node_id,
                        source_port=source.source_port,
                        target_node_id=target.target_node_id,
                        target_port=target.target_port,
                        metadata={"bypassed_node_id": node_id},
                    )
                )
        edges = retained

    active_ids = {node.id for node in active_nodes}
    edges = [
        edge
        for edge in edges
        if edge.source_node_id in active_ids and edge.target_node_id in active_ids
    ]

    active_incoming: dict[tuple[str, str], list[WorkflowEdge]] = defaultdict(list)
    for edge in edges:
        active_incoming[(edge.target_node_id, edge.target_port)].append(edge)

    def upstream_binding(source_node_id: str) -> NodeInputBinding | None:
        seen: set[str] = set()
        current = source_node_id
        while current in disabled_ids and current not in seen:
            seen.add(current)
            incoming = [edge for edge in original_edges if edge.target_node_id == current]
            if incoming:
                current = incoming[0].source_node_id
                if current in active_ids:
                    return NodeInputBinding(
                        source_node_id=current,
                        source_port=incoming[0].source_port,
                    )
                continue
            node = next((item for item in workflow.nodes if item.id == current), None)
            if node and node.inputs:
                return NodeInputBinding.model_validate(next(iter(node.inputs.values())))
            break
        return None

    normalized_nodes = []
    for node in active_nodes:
        inputs = dict(node.inputs)
        for name, raw_binding in list(inputs.items()):
            binding = NodeInputBinding.model_validate(raw_binding)
            if binding.source_node_id in disabled_ids:
                replacement = upstream_binding(binding.source_node_id)
                if replacement is not None:
                    inputs[name] = replacement
        for (target_id, target_port), candidates in active_incoming.items():
            if target_id == node.id and target_port in inputs and candidates:
                binding = NodeInputBinding.model_validate(inputs[target_port])
                if binding.source_node_id in disabled_ids:
                    inputs[target_port] = NodeInputBinding(
                        source_node_id=candidates[0].source_node_id,
                        source_port=candidates[0].source_port,
                    )
        normalized_nodes.append(node.model_copy(update={"inputs": inputs}))

    outputs = []
    for output in workflow.outputs:
        if output.source_node_id not in disabled_ids:
            outputs.append(output)
            continue
        replacement = upstream_binding(output.source_node_id)
        if replacement and replacement.source_node_id:
            outputs.append(
                output.model_copy(
                    update={
                        "source_node_id": replacement.source_node_id,
                        "source_port": replacement.source_port or output.source_port,
                    }
                )
            )

    return workflow.model_copy(
        update={"nodes": normalized_nodes, "edges": edges, "outputs": outputs}
    )
