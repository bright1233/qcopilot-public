import asyncio

from app.workflow.compiler import WorkflowCompiler
from app.workflow.registry import build_gis_tool_registry
from app.workflow.runtime import (
    ExecutionContext,
    LocalWorkflowExecutor,
    WorkflowRuntimeController,
)
from app.workflow.schemas import (
    ArtifactRef,
    LayerDescriptor,
    RetryPolicy,
    ToolExecutionResult,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
)
from app.workflow.validators import ValidationContext


def test_local_executor_runs_fixed_handlers_and_reports_artifact() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_runtime",
        project_id="project_001",
        name="runtime",
        nodes=[
            WorkflowNode(
                id="fix",
                tool_name="vector.fix_geometries",
                inputs={"input": {"layer_id": "source"}},
            )
        ],
        outputs=[
            {
                "name": "result",
                "data_type": "AnyVector",
                "source_node_id": "fix",
                "source_port": "output",
            }
        ],
    )
    layer = LayerDescriptor(
        id="source",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )
    compiled = WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow, ValidationContext(project_id="project_001", layers={"source": layer})
    )

    def handler(node, inputs, params, context):
        return ToolExecutionResult(
            outputs={
                "output": ArtifactRef(
                    id="a1", artifact_type="vector", format="geojson", storage_uri="memory://a1"
                )
            },
            metrics={"node": node.node.id},
        )

    result = asyncio.run(
        LocalWorkflowExecutor(handler).execute(compiled, ExecutionContext("run_1", "project_001"))
    )
    assert result.status == "completed"
    assert result.outputs["result"].id == "a1"
    assert any(event.event_type == "workflow.node.completed" for event in result.events)


def test_local_executor_never_calls_disabled_node_handler() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_runtime_disabled",
        project_id="project_001",
        name="runtime disabled",
        nodes=[
            WorkflowNode(
                id="a",
                tool_name="vector.fix_geometries",
                inputs={"input": {"layer_id": "source"}},
            ),
            WorkflowNode(
                id="b",
                tool_name="vector.reproject",
                inputs={"input": {"source_node_id": "a", "source_port": "output"}},
                params={"target_crs": "EPSG:3857"},
                metadata={"disabled": True},
            ),
            WorkflowNode(
                id="c",
                tool_name="vector.fix_geometries",
                inputs={"input": {"source_node_id": "b", "source_port": "output"}},
            ),
        ],
        edges=[
            WorkflowEdge(
                id="a_b",
                source_node_id="a",
                source_port="output",
                target_node_id="b",
                target_port="input",
            ),
            WorkflowEdge(
                id="b_c",
                source_node_id="b",
                source_port="output",
                target_node_id="c",
                target_port="input",
            ),
        ],
    )
    layer = LayerDescriptor(
        id="source",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )
    compiled = WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow, ValidationContext(project_id="project_001", layers={"source": layer})
    )
    called: list[str] = []

    def handler(node, inputs, params, context):
        called.append(node.node.id)
        return ToolExecutionResult(
            outputs={
                "output": ArtifactRef(
                    id=f"artifact-{node.node.id}",
                    artifact_type="vector",
                    format="geojson",
                    storage_uri=f"memory://{node.node.id}",
                )
            }
        )

    result = asyncio.run(
        LocalWorkflowExecutor(handler).execute(
            compiled, ExecutionContext("run_disabled", "project_001")
        )
    )

    assert called == ["a", "c"]
    assert result.node_statuses["b"] == "skipped"
    assert any(
        event.event_type == "workflow.node.skipped" and event.data["node_id"] == "b"
        for event in result.events
    )


def test_local_executor_honors_cooperative_cancel() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_cancel",
        project_id="project_001",
        name="cancel",
        nodes=[
            WorkflowNode(
                id="fix",
                tool_name="vector.fix_geometries",
                inputs={"input": {"layer_id": "source"}},
            )
        ],
    )
    layer = LayerDescriptor(
        id="source",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )
    compiled = WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow, ValidationContext(project_id="project_001", layers={"source": layer})
    )

    async def handler(node, inputs, params, context):
        context.request_cancel()
        await context.check_cancelled()
        return ToolExecutionResult()

    result = asyncio.run(
        LocalWorkflowExecutor(handler).execute(compiled, ExecutionContext("run_2", "project_001"))
    )
    assert result.status == "cancelled"
    assert any(event.event_type == "workflow.cancelled" for event in result.events)


def test_retry_only_retries_explicit_transient_errors() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_retry",
        project_id="project_001",
        name="retry",
        nodes=[
            WorkflowNode(
                id="fix",
                tool_name="vector.fix_geometries",
                inputs={"input": {"layer_id": "source"}},
                retry_policy=RetryPolicy(max_attempts=2, retryable_errors=["TransientError"]),
            )
        ],
    )
    layer = LayerDescriptor(
        id="source",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )
    compiled = WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow, ValidationContext(project_id="project_001", layers={"source": layer})
    )
    calls = {"count": 0}

    async def handler(node, inputs, params, context):
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("TransientError: storage timeout")
        return ToolExecutionResult()

    result = asyncio.run(
        LocalWorkflowExecutor(handler).execute(
            compiled, ExecutionContext("run_retry", "project_001")
        )
    )
    assert result.status == "completed"
    assert calls["count"] == 2
    assert any(event.event_type == "workflow.node.retry" for event in result.events)


def test_resume_does_not_rerun_completed_node() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_resume",
        project_id="project_001",
        name="resume",
        nodes=[
            WorkflowNode(
                id="a",
                tool_name="vector.fix_geometries",
                inputs={"input": {"layer_id": "source"}},
            ),
            WorkflowNode(
                id="b",
                tool_name="vector.fix_geometries",
                inputs={"input": {"source_node_id": "a", "source_port": "output"}},
            ),
        ],
        edges=[
            {
                "id": "a_b",
                "source_node_id": "a",
                "source_port": "output",
                "target_node_id": "b",
                "target_port": "input",
            }
        ],
    )
    layer = LayerDescriptor(
        id="source",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )
    compiled = WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow, ValidationContext(project_id="project_001", layers={"source": layer})
    )
    calls: list[str] = []

    def handler(node, inputs, params, context):
        calls.append(node.node.id)
        return ToolExecutionResult()

    result = asyncio.run(
        LocalWorkflowExecutor(handler).execute(
            compiled,
            ExecutionContext("run_resume", "project_001"),
            initial_statuses={"a": "completed"},
            existing_outputs={"a": ToolExecutionResult()},
        )
    )
    assert result.status == "completed"
    assert calls == ["b"]


def test_runtime_controller_exposes_cancel_pause_resume() -> None:
    controller = WorkflowRuntimeController()
    context = ExecutionContext("run_control", "project_001")
    controller.register(context)
    controller.pause("run_control")
    controller.resume("run_control")
    controller.cancel("run_control")
    assert context._cancel_event.is_set()
