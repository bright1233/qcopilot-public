"""Run the two repeatable Stage 2 GIS chains through the real service/Worker.

The probe uses the seeded, project-scoped layers in ``project_001`` and the
same ``WorkflowService.execute`` path used by the API.  It intentionally does
not call the HTTP login endpoint so the development gate can be run without
creating or rotating credentials; authorization remains covered by the API
test suite and the authenticated E2E gate.
"""

from __future__ import annotations

import asyncio
import json
import os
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

PROJECT_ID = os.environ.get("QCOPILOT_STAGE2_PROJECT", "project_001")
LAYER_IDS = ["stage75_faults", "stage75_au_anomaly", "stage75_dem"]
ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage2" / "evidence"
HISTORY = EVIDENCE / "stage2-real-workflow-runs.json"


def _definition() -> WorkflowDefinition:
    suffix = uuid4().hex[:12]
    return WorkflowDefinition(
        workflow_id=f"stage2_real_{suffix}",
        version=1,
        name="阶段 2 真实空间分析链",
        description="断层缓冲与 Au 异常面叠加，同时完成 DEM 裁剪、坡度和统计。",
        project_id=PROJECT_ID,
        nodes=[
            WorkflowNode(
                id="fault_buffer",
                tool_name="vector.buffer",
                label="断层 2 km 缓冲",
                inputs={"input": {"layer_id": "stage75_faults"}},
                params={"distance": 2000.0, "distance_unit": "m", "segments": 8},
            ),
            WorkflowNode(
                id="au_intersection",
                tool_name="vector.intersection",
                label="与 Au 异常面叠加",
                inputs={
                    "left": {
                        "source_node_id": "fault_buffer",
                        "source_port": "output",
                    },
                    "right": {"layer_id": "stage75_au_anomaly"},
                },
            ),
            WorkflowNode(
                id="dem_clip",
                tool_name="raster.clip",
                label="DEM 研究区裁剪",
                inputs={
                    "input": {"layer_id": "stage75_dem"},
                    "mask": {"layer_id": "stage75_au_anomaly"},
                },
                params={"crop": True, "all_touched": True},
            ),
            WorkflowNode(
                id="slope",
                tool_name="raster.slope",
                label="坡度计算",
                inputs={
                    "dem": {"source_node_id": "dem_clip", "source_port": "output"}
                },
                params={"unit": "degree"},
            ),
            WorkflowNode(
                id="slope_stats",
                tool_name="raster.statistics",
                label="坡度统计",
                inputs={
                    "input": {"source_node_id": "slope", "source_port": "output"}
                },
            ),
        ],
        edges=[
            WorkflowEdge(
                id="edge_buffer_intersection",
                source_node_id="fault_buffer",
                source_port="output",
                target_node_id="au_intersection",
                target_port="left",
            ),
            WorkflowEdge(
                id="edge_clip_slope",
                source_node_id="dem_clip",
                source_port="output",
                target_node_id="slope",
                target_port="dem",
            ),
            WorkflowEdge(
                id="edge_slope_stats",
                source_node_id="slope",
                source_port="output",
                target_node_id="slope_stats",
                target_port="input",
            ),
        ],
        outputs=[
            WorkflowOutput(
                name="au_overlay",
                data_type="AnyVector",
                source_node_id="au_intersection",
                source_port="output",
            ),
            WorkflowOutput(
                name="slope_raster",
                data_type="AnyRaster",
                source_node_id="slope",
                source_port="output",
            ),
            WorkflowOutput(
                name="slope_statistics",
                data_type="Table",
                source_node_id="slope_stats",
                source_port="output",
            ),
        ],
        metadata={"stage": "stage2", "real_validation": True},
        created_by="stage2-real-probe",
        source_type="manual",
    )


async def _run() -> dict:
    resolver = ProjectLayerInputResolver()
    layers = resolver.resolve_descriptors(PROJECT_ID, LAYER_IDS)
    definition = _definition()
    validation = workflow_service.validate(definition, layers=layers, confirmed=True)
    if not validation.valid:
        raise RuntimeError(
            "Stage 2 definition validation failed: "
            + "; ".join(item.message for item in validation.errors)
        )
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
        raise RuntimeError(
            f"Stage 2 workflow did not complete: {snapshot['run'] if snapshot else None}"
        )
    outputs = snapshot["run"]["output_artifacts_json"]
    required = {"au_overlay", "slope_raster", "slope_statistics"}
    if not required.issubset(outputs):
        raise RuntimeError(f"Stage 2 outputs are incomplete: {sorted(outputs)}")
    published_run = workflow_service.get_run(run.id)
    published_layers = [
        item.model_dump(mode="json") for item in (published_run.layers if published_run else [])
    ]
    if not published_layers:
        raise RuntimeError("Stage 2 completed without publishing result layer descriptors")
    output_artifacts = {item["id"]: item for item in snapshot["artifacts"]}
    evidence = {
        "status": "REAL_ENV_PASS",
        "checked_at": datetime.now(UTC).isoformat(),
        "project_id": PROJECT_ID,
        "workflow_run_id": run.id,
        "workflow_id": definition.workflow_id,
        "validation": validation.model_dump(mode="json"),
        "node_statuses": {
            item["node_id"]: item["status"] for item in snapshot["nodes"]
        },
        "outputs": outputs,
        "published_layers": published_layers,
        "artifacts": [output_artifacts[item["id"]] for item in outputs.values()],
        "layer_ids": LAYER_IDS,
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "stage2-real-workflow.json").write_text(
        json.dumps(evidence, ensure_ascii=True, indent=2, default=str), encoding="utf-8"
    )
    history: list[dict] = []
    if HISTORY.exists():
        try:
            loaded = json.loads(HISTORY.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                history = loaded
        except (OSError, json.JSONDecodeError):
            history = []
    history.append(evidence)
    HISTORY.write_text(
        json.dumps(history[-20:], ensure_ascii=True, indent=2, default=str), encoding="utf-8"
    )
    return evidence


def main() -> None:
    result = asyncio.run(_run())
    print(json.dumps(result, ensure_ascii=True, indent=2, default=str))


if __name__ == "__main__":
    main()
