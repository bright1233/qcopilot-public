"""Run the Stage 2 network-analysis batch through the real Celery GIS worker."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workflow.project_inputs import ProjectLayerInputResolver  # noqa: E402
from app.workflow.schemas import (  # noqa: E402
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
    WorkflowOutput,
)
from app.workflow.service import workflow_service  # noqa: E402

PROJECT_ID = "project_001"
EVIDENCE = (
    Path(__file__).resolve().parents[2]
    / "runtime"
    / "stage2"
    / "evidence"
    / "stage2-network.json"
)


def _definition() -> WorkflowDefinition:
    suffix = uuid4().hex[:12]
    nodes = [
        WorkflowNode(
            id="samples",
            tool_name="vector.points_along_lines",
            inputs={"input": {"layer_id": "stage75_faults"}},
            params={"interval": 500, "include_end": True},
        ),
        WorkflowNode(
            id="origins",
            tool_name="vector.select_by_attribute",
            inputs={"input": {"source_node_id": "samples", "source_port": "output"}},
            params={"expression": "distance == 0"},
        ),
        WorkflowNode(
            id="destinations",
            tool_name="vector.select_by_attribute",
            inputs={"input": {"source_node_id": "samples", "source_port": "output"}},
            params={"expression": "distance > 2500"},
        ),
        WorkflowNode(
            id="route",
            tool_name="vector.network_shortest_path",
            inputs={
                "network": {"layer_id": "stage75_faults"},
                "origins": {"source_node_id": "origins", "source_port": "output"},
                "destinations": {
                    "source_node_id": "destinations",
                    "source_port": "output",
                },
            },
        ),
        WorkflowNode(
            id="service_area",
            tool_name="vector.network_service_area",
            inputs={
                "network": {"layer_id": "stage75_faults"},
                "origins": {"source_node_id": "origins", "source_port": "output"},
            },
            params={"max_distance": 3000},
        ),
    ]
    edges = []
    for target in ("origins", "destinations"):
        edges.append(
            WorkflowEdge(
                id=f"samples_{target}",
                source_node_id="samples",
                source_port="output",
                target_node_id=target,
                target_port="input",
            )
        )
    for source, target, port in (
        ("origins", "route", "origins"),
        ("destinations", "route", "destinations"),
        ("origins", "service_area", "origins"),
    ):
        edges.append(
            WorkflowEdge(
                id=f"{source}_{target}",
                source_node_id=source,
                source_port="output",
                target_node_id=target,
                target_port=port,
            )
        )
    return WorkflowDefinition(
        workflow_id=f"stage2_network_{suffix}",
        version=1,
        name="阶段 2 网络分析真实验收",
        project_id=PROJECT_ID,
        nodes=nodes,
        edges=edges,
        outputs=[
            WorkflowOutput(
                name="route",
                data_type="LineString",
                source_node_id="route",
                source_port="output",
            ),
            WorkflowOutput(
                name="service_area",
                data_type="LineString",
                source_node_id="service_area",
                source_port="output",
            ),
        ],
        metadata={"stage": "stage2", "real_validation": True},
        created_by="stage2-network-probe",
        source_type="manual",
    )


async def _run() -> dict:
    layers = ProjectLayerInputResolver().resolve_descriptors(PROJECT_ID, ["stage75_faults"])
    definition = _definition()
    validation = workflow_service.validate(definition, layers=layers, confirmed=True)
    if not validation.valid:
        raise RuntimeError("; ".join(item.message for item in validation.errors))
    run = await workflow_service.execute(
        definition,
        project_id=PROJECT_ID,
        layers=layers,
        input_values={},
        confirmed=True,
    )
    deadline = time.monotonic() + 240
    snapshot = None
    while time.monotonic() < deadline:
        snapshot = workflow_service.persistence.load_run_snapshot(run.id)
        if snapshot and snapshot["run"]["status"] in {"completed", "failed", "cancelled"}:
            break
        await asyncio.sleep(1)
    if snapshot is None or snapshot["run"]["status"] != "completed":
        raise RuntimeError(f"network workflow failed: {snapshot}")
    outputs = snapshot["run"]["output_artifacts_json"]
    if set(outputs) != {"route", "service_area"}:
        raise RuntimeError(f"network outputs are incomplete: {outputs}")
    evidence = {
        "status": "REAL_ENV_PASS",
        "checked_at": datetime.now(UTC).isoformat(),
        "workflow_run_id": run.id,
        "node_statuses": {item["node_id"]: item["status"] for item in snapshot["nodes"]},
        "outputs": outputs,
    }
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(evidence, ensure_ascii=True, indent=2), encoding="utf-8")
    return evidence


def main() -> None:
    print(json.dumps(asyncio.run(_run()), ensure_ascii=True))


if __name__ == "__main__":
    main()
