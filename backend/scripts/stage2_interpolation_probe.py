"""Run the Stage 2 interpolation batch through the real Celery GIS worker."""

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
SOURCE_LAYERS = ["stage75_faults", "stage75_dem"]
ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage2" / "evidence" / "stage2-interpolation.json"


def _definition() -> WorkflowDefinition:
    suffix = uuid4().hex[:12]
    nodes = [
        WorkflowNode(
            id="samples",
            tool_name="vector.points_along_lines",
            inputs={"input": {"layer_id": "stage75_faults"}},
            params={"interval": 300, "include_end": True},
        )
    ]
    edges: list[WorkflowEdge] = []
    outputs: list[WorkflowOutput] = []
    for node_id, tool_name in (
        ("nearest", "raster.nearest_interpolation"),
        ("tin", "raster.tin_interpolation"),
        ("rbf", "raster.rbf_interpolation"),
    ):
        params: dict = {"value_field": "distance", "nodata": -9999}
        if node_id == "rbf":
            params.update({"kernel": "thin_plate_spline", "smoothing": 0.1})
        nodes.append(
            WorkflowNode(
                id=node_id,
                tool_name=tool_name,
                inputs={
                    "points": {"source_node_id": "samples", "source_port": "output"},
                    "template": {"layer_id": "stage75_dem"},
                },
                params=params,
            )
        )
        edges.append(
            WorkflowEdge(
                id=f"edge_samples_{node_id}",
                source_node_id="samples",
                source_port="output",
                target_node_id=node_id,
                target_port="points",
            )
        )
        outputs.append(
            WorkflowOutput(
                name=f"{node_id}_surface",
                data_type="AnyRaster",
                source_node_id=node_id,
                source_port="output",
            )
        )
    return WorkflowDefinition(
        workflow_id=f"stage2_interpolation_{suffix}",
        version=1,
        name="阶段 2 插值算法真实验收",
        project_id=PROJECT_ID,
        nodes=nodes,
        edges=edges,
        outputs=outputs,
        metadata={"stage": "stage2", "real_validation": True},
        created_by="stage2-interpolation-probe",
        source_type="manual",
    )


async def _run() -> dict:
    layers = ProjectLayerInputResolver().resolve_descriptors(PROJECT_ID, SOURCE_LAYERS)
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
        raise RuntimeError(f"interpolation workflow failed: {snapshot}")
    expected = {"nearest_surface", "tin_surface", "rbf_surface"}
    output_map = snapshot["run"]["output_artifacts_json"]
    if set(output_map) != expected:
        raise RuntimeError(f"interpolation outputs are incomplete: {sorted(output_map)}")
    evidence = {
        "status": "REAL_ENV_PASS",
        "checked_at": datetime.now(UTC).isoformat(),
        "workflow_run_id": run.id,
        "node_statuses": {item["node_id"]: item["status"] for item in snapshot["nodes"]},
        "outputs": output_map,
    }
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(evidence, ensure_ascii=True, indent=2), encoding="utf-8")
    return evidence


def main() -> None:
    print(json.dumps(asyncio.run(_run()), ensure_ascii=True))


if __name__ == "__main__":
    main()
