from app.workflow.compiler import Scheduler, WorkflowCompiler
from app.workflow.registry import build_gis_tool_registry
from app.workflow.schemas import LayerDescriptor, WorkflowDefinition, WorkflowEdge, WorkflowNode
from app.workflow.validators import ValidationContext


def test_compiler_resolves_dag_and_scheduler_releases_parallel_nodes() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_compile",
        project_id="project_001",
        name="parallel",
        nodes=[
            WorkflowNode(
                id="a", tool_name="vector.fix_geometries", inputs={"input": {"layer_id": "source"}}
            ),
            WorkflowNode(
                id="b",
                tool_name="vector.buffer",
                inputs={"input": {"source_node_id": "a", "source_port": "output"}},
                params={"distance": 10, "distance_unit": "m"},
            ),
            WorkflowNode(
                id="c",
                tool_name="vector.reproject",
                inputs={"input": {"source_node_id": "a", "source_port": "output"}},
                params={"target_crs": "EPSG:3857"},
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
                id="a_c",
                source_node_id="a",
                source_port="output",
                target_node_id="c",
                target_port="input",
            ),
        ],
    )
    source = LayerDescriptor(
        id="source",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )
    context = ValidationContext(project_id="project_001", layers={"source": source})
    executable = WorkflowCompiler(build_gis_tool_registry()).compile(workflow, context)
    scheduler = Scheduler(executable)
    assert scheduler.ready_nodes()[0].node.id == "a"
    scheduler.mark("a", "completed")
    assert {node.node.id for node in scheduler.ready_nodes()} == {"b", "c"}
    assert executable.node_map["b"].bindings[0].source_node_id == "a"


def test_compiler_bypasses_disabled_node_and_scheduler_marks_it_skipped() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_disabled",
        project_id="project_001",
        name="disabled passthrough",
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
                tool_name="vector.buffer",
                inputs={"input": {"source_node_id": "b", "source_port": "output"}},
                params={"distance": 10, "distance_unit": "m"},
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
    source = LayerDescriptor(
        id="source",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )

    executable = WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow,
        ValidationContext(project_id="project_001", layers={"source": source}),
    )
    scheduler = Scheduler(executable)

    assert set(executable.node_map) == {"a", "c"}
    assert scheduler.statuses["b"] == "skipped"
    assert executable.node_map["c"].dependencies == ("a",)
    assert executable.node_map["c"].bindings[0].source_node_id == "a"
    assert executable.definition.edges[0].metadata["bypassed_node_id"] == "b"


def test_compiler_ignores_disabled_edge() -> None:
    workflow = WorkflowDefinition(
        workflow_id="wf_disabled_edge",
        project_id="project_001",
        name="disabled edge",
        nodes=[
            WorkflowNode(
                id="a",
                tool_name="vector.fix_geometries",
                inputs={"input": {"layer_id": "source"}},
            ),
            WorkflowNode(
                id="b",
                tool_name="vector.fix_geometries",
                inputs={"input": {"layer_id": "source"}},
            ),
        ],
        edges=[
            WorkflowEdge(
                id="a_b",
                source_node_id="a",
                source_port="output",
                target_node_id="b",
                target_port="input",
                metadata={"disabled": True},
            )
        ],
    )
    source = LayerDescriptor(
        id="source",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:3857",
    )

    executable = WorkflowCompiler(build_gis_tool_registry()).compile(
        workflow,
        ValidationContext(project_id="project_001", layers={"source": source}),
    )

    assert executable.definition.edges == []
    assert executable.node_map["b"].dependencies == ()
