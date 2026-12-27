from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.workflow.data_nodes import resolve_definition
from app.workflow.graph import is_disabled, materialize_executable_workflow
from app.workflow.registry import GISToolRegistry
from app.workflow.schemas import NodeInputBinding, WorkflowDefinition, WorkflowNode
from app.workflow.validators import ValidationContext, WorkflowValidator


@dataclass(frozen=True)
class ResolvedBinding:
    input_name: str
    value: Any = None
    source_node_id: str | None = None
    source_port: str | None = None
    layer_id: str | None = None
    artifact_id: str | None = None


@dataclass(frozen=True)
class ExecutableNode:
    node: WorkflowNode
    dependencies: tuple[str, ...]
    bindings: tuple[ResolvedBinding, ...]
    resource_class: str
    handler: str


@dataclass(frozen=True)
class ExecutableWorkflow:
    definition: WorkflowDefinition
    nodes: tuple[ExecutableNode, ...]
    topological_order: tuple[str, ...]
    outputs: tuple[dict[str, Any], ...]
    disabled_node_ids: tuple[str, ...] = ()

    @property
    def node_map(self) -> dict[str, ExecutableNode]:
        return {item.node.id: item for item in self.nodes}


class WorkflowCompiler:
    def __init__(
        self, registry: GISToolRegistry, validator: WorkflowValidator | None = None
    ) -> None:
        self.registry = registry
        self.validator = validator or WorkflowValidator(registry)

    def compile(
        self, workflow: WorkflowDefinition, context: ValidationContext
    ) -> ExecutableWorkflow:
        workflow = self.validator.expand(workflow)
        validation = self.validator.validate(workflow, context)
        if not validation.valid:
            messages = "; ".join(issue.message for issue in validation.errors)
            raise ValueError(f"Workflow validation failed: {messages}")
        disabled_node_ids = tuple(node.id for node in workflow.nodes if is_disabled(node.metadata))
        workflow = materialize_executable_workflow(workflow)
        edge_dependencies: dict[str, set[str]] = {node.id: set() for node in workflow.nodes}
        edge_bindings: dict[str, dict[str, NodeInputBinding]] = {
            node.id: {} for node in workflow.nodes
        }
        for edge in workflow.edges:
            edge_dependencies[edge.target_node_id].add(edge.source_node_id)
            edge_bindings[edge.target_node_id][edge.target_port] = NodeInputBinding(
                source_node_id=edge.source_node_id,
                source_port=edge.source_port,
            )
        executable: list[ExecutableNode] = []
        for node in workflow.nodes:
            definition = resolve_definition(node, self.registry)
            merged_inputs = dict(node.inputs)
            # The visual editor persists connections as edges.  Materialize
            # those edges as runtime bindings unless the node already carries
            # an explicit value/reference for the same port.
            for port, binding in edge_bindings[node.id].items():
                current = (
                    NodeInputBinding.model_validate(merged_inputs[port])
                    if port in merged_inputs
                    else None
                )
                if current is None or (
                    isinstance(current.value, dict) and "$workflow_input" in current.value
                ):
                    merged_inputs[port] = binding
            bindings = tuple(
                self._resolve_binding(name, binding) for name, binding in merged_inputs.items()
            )
            executable.append(
                ExecutableNode(
                    node=node,
                    dependencies=tuple(sorted(edge_dependencies[node.id])),
                    bindings=bindings,
                    resource_class=definition.resource_class,
                    handler=definition.handler,
                )
            )
        return ExecutableWorkflow(
            definition=workflow,
            nodes=tuple(executable),
            topological_order=tuple(validation.ordered_node_ids),
            outputs=tuple(output.model_dump() for output in workflow.outputs),
            disabled_node_ids=disabled_node_ids,
        )

    @staticmethod
    def _resolve_binding(name: str, binding: NodeInputBinding) -> ResolvedBinding:
        binding = NodeInputBinding.model_validate(binding)
        return ResolvedBinding(
            input_name=name,
            value=binding.value,
            source_node_id=binding.source_node_id,
            source_port=binding.source_port,
            layer_id=binding.layer_id,
            artifact_id=binding.artifact_id,
        )


@dataclass
class Scheduler:
    workflow: ExecutableWorkflow
    statuses: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for node_id in self.workflow.disabled_node_ids:
            self.statuses.setdefault(node_id, "skipped")
        for node_id in self.workflow.topological_order:
            self.statuses.setdefault(node_id, "pending")

    def mark(self, node_id: str, status: str) -> None:
        if node_id not in self.workflow.node_map:
            raise KeyError(node_id)
        self.statuses[node_id] = status

    def ready_nodes(self) -> list[ExecutableNode]:
        ready: list[ExecutableNode] = []
        for node_id in self.workflow.topological_order:
            if self.statuses[node_id] != "pending":
                continue
            current = self.workflow.node_map[node_id]
            dependencies = [self.statuses[item] for item in current.dependencies]
            if any(status in {"failed", "cancelled", "skipped"} for status in dependencies):
                if current.node.continue_on_error:
                    self.statuses[node_id] = "ready"
                else:
                    self.statuses[node_id] = "skipped"
                continue
            if all(status == "completed" for status in dependencies):
                self.statuses[node_id] = "ready"
                ready.append(current)
        return ready

    def completed(self) -> bool:
        return all(
            status in {"completed", "skipped", "cancelled"} for status in self.statuses.values()
        )

    def failed(self) -> bool:
        return any(status == "failed" for status in self.statuses.values())
