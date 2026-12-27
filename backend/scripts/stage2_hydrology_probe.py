"""Run the Stage 2 hydrology chain through the real Celery GIS worker."""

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
    / "stage2-hydrology.json"
)


def _definition() -> WorkflowDefinition:
    suffix = uuid4().hex[:12]
    return WorkflowDefinition(
        workflow_id=f"stage2_hydrology_{suffix}",
        version=1,
        name="阶段 2 水文基础算法真实验收",
        project_id=PROJECT_ID,
        nodes=[
            WorkflowNode(
                id="fill",
                tool_name="raster.fill_sinks",
                inputs={"dem": {"layer_id": "stage75_dem"}},
            ),
            WorkflowNode(
                id="direction",
                tool_name="raster.flow_direction_d8",
                inputs={"dem": {"source_node_id": "fill", "source_port": "output"}},
            ),
            WorkflowNode(
                id="accumulation",
                tool_name="raster.flow_accumulation",
                inputs={
                    "flow_direction": {
                        "source_node_id": "direction",
                        "source_port": "output",
                    }
                },
            ),
        ],
        edges=[
            WorkflowEdge(
                id="fill_direction",
                source_node_id="fill",
                source_port="output",
                target_node_id="direction",
                target_port="dem",
            ),
            WorkflowEdge(
                id="direction_accumulation",
                source_node_id="direction",
                source_port="output",
                target_node_id="accumulation",
                target_port="flow_direction",
            ),
        ],
        outputs=[
            WorkflowOutput(
                name="flow_accumulation",
                data_type="AnyRaster",
                source_node_id="accumulation",
                source_port="output",
            )
        ],
        metadata={"stage": "stage2", "real_validation": True},
        created_by="stage2-hydrology-probe",
        source_type="manual",
    )


async def _run() -> dict:
    layers = ProjectLayerInputResolver().resolve_descriptors(PROJECT_ID, ["stage75_dem"])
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
        raise RuntimeError(f"hydrology workflow failed: {snapshot}")
    output = snapshot["run"]["output_artifacts_json"].get("flow_accumulation")
    if not output or output.get("artifact_type") != "raster":
        raise RuntimeError(f"hydrology output is invalid: {output}")
    evidence = {
        "status": "REAL_ENV_PASS",
        "checked_at": datetime.now(UTC).isoformat(),
        "workflow_run_id": run.id,
        "node_statuses": {item["node_id"]: item["status"] for item in snapshot["nodes"]},
        "output": output,
    }
    EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE.write_text(json.dumps(evidence, ensure_ascii=True, indent=2), encoding="utf-8")
    return evidence


def main() -> None:
    print(json.dumps(asyncio.run(_run()), ensure_ascii=True))


if __name__ == "__main__":
    main()
