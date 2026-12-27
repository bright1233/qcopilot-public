"""Run a real Hongya hazard-priority GIS workflow through the Stage 6 engine."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import geopandas as gpd

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

SCENARIO_ROOT = Path(__file__).resolve().parents[2] / "data" / "sichuan_hongya_geohazard_closure"
ARTIFACT_ROOT = SCENARIO_ROOT / "managed_assets" / "workflow_artifacts"
os.environ["QCOPILOT_ARTIFACT_ROOT"] = str(ARTIFACT_ROOT)
# Persist this closure run so the API can recover it after a process restart.
# The executor remains local here; no Celery/RabbitMQ acceptance is implied.
os.environ.setdefault("QCOPILOT_WORKFLOW_PERSISTENCE", "postgres")
os.environ.setdefault("QCOPILOT_WORKFLOW_EXECUTOR", "local")

from app.core.config import settings  # noqa: E402
from app.workflow.persistence import WorkflowPersistence  # noqa: E402
from app.workflow.schemas import (  # noqa: E402
    LayerDescriptor,
    NodeInputBinding,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
    WorkflowOutput,
)
from app.workflow.service import WorkflowService  # noqa: E402

PROJECT_ID = "project_hongya_geohazard"
SOURCE_LAYER_ID = "layer_hongya_hazard_points"
SOURCE_FILE = SCENARIO_ROOT / "processed" / "hazard_points_sanitized.geojson"
EVIDENCE_FILE = SCENARIO_ROOT / "metadata" / "hongya_workflow_run.json"


def _definition(source: LayerDescriptor) -> WorkflowDefinition:
    return WorkflowDefinition(
        workflow_id="wf_hongya_hazard_priority_buffer",
        version=1,
        name="洪雅县中型隐患点 500 米治理优先区",
        description="真实隐患点数据重投影、筛选中型隐患点并生成 500 米治理优先区。",
        project_id=PROJECT_ID,
        nodes=[
            WorkflowNode(
                id="reproject_hazards",
                tool_name="vector.reproject",
                label="隐患点重投影",
                inputs={"input": NodeInputBinding(layer_id=source.id)},
                params={"target_crs": "EPSG:32648"},
            ),
            WorkflowNode(
                id="select_medium_hazards",
                tool_name="vector.select_by_attribute",
                label="筛选中型隐患点",
                inputs={
                    "input": NodeInputBinding(
                        source_node_id="reproject_hazards", source_port="output"
                    )
                },
                params={"expression": "danger_level == '中型'"},
            ),
            WorkflowNode(
                id="priority_buffer",
                tool_name="vector.buffer",
                label="生成 500 米治理优先区",
                inputs={
                    "input": NodeInputBinding(
                        source_node_id="select_medium_hazards", source_port="output"
                    )
                },
                params={"distance": 500, "distance_unit": "m", "segments": 8},
            ),
        ],
        edges=[
            WorkflowEdge(
                id="edge_reproject_select",
                source_node_id="reproject_hazards",
                source_port="output",
                target_node_id="select_medium_hazards",
                target_port="input",
            ),
            WorkflowEdge(
                id="edge_select_buffer",
                source_node_id="select_medium_hazards",
                source_port="output",
                target_node_id="priority_buffer",
                target_port="input",
            ),
        ],
        outputs=[
            WorkflowOutput(
                name="hazard_priority_buffer",
                data_type="AnyVector",
                source_node_id="priority_buffer",
                source_port="output",
            )
        ],
        metadata={
            "scenario_id": "sichuan_hongya_geohazard_closure",
            "real_source": str(SOURCE_FILE),
        },
        created_by="user_admin",
        source_type="manual",
    )


async def _run() -> dict[str, object]:
    workflow_service = WorkflowService(
        persistence=WorkflowPersistence(settings.database_url)
    )
    source_frame = gpd.read_file(SOURCE_FILE)
    source = LayerDescriptor(
        id=SOURCE_LAYER_ID,
        project_id=PROJECT_ID,
        name="洪雅县地质灾害隐患点",
        layer_type="vector",
        geometry_type="Point",
        crs="EPSG:4326",
        format="GeoJSON",
        storage_uri=str(SOURCE_FILE),
        bbox=[float(value) for value in source_frame.total_bounds],
        feature_count=len(source_frame),
        fields={str(column): str(dtype) for column, dtype in source_frame.dtypes.items()},
    )
    workflow_service.vector_data.put(SOURCE_LAYER_ID, source_frame)
    definition = _definition(source)
    validation = workflow_service.validate(definition, layers=[source], confirmed=True)
    if not validation.valid:
        raise RuntimeError(validation.model_dump_json())
    run = await workflow_service.execute(
        definition,
        project_id=PROJECT_ID,
        layers=[source],
        input_values={SOURCE_LAYER_ID: SOURCE_LAYER_ID},
        confirmed=True,
    )
    durable_run = workflow_service.get_run(run.id)
    payload = {
        "workflow_id": definition.workflow_id,
        "project_id": PROJECT_ID,
        "source_file": str(SOURCE_FILE),
        "source_feature_count": len(source_frame),
        "validation": validation.model_dump(mode="json"),
        "run_id": run.id,
        "status": run.status,
        "executor": run.executor,
        "node_statuses": run.node_statuses,
        "artifacts": run.artifacts,
        "layers": [item.model_dump(mode="json") for item in run.layers],
        "error": run.error,
        "events": run.events,
        "persistence": "postgres",
        "durable_recovery_check": {
            "status": durable_run.status if durable_run else "missing",
            "artifact_count": len(durable_run.artifacts) if durable_run else 0,
            "layer_count": len(durable_run.layers) if durable_run else 0,
        },
    }
    EVIDENCE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    print(json.dumps(asyncio.run(_run()), ensure_ascii=False))
