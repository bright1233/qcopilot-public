"""Deterministic Stage 6 planning, GIS, runtime, security and performance checks."""

from __future__ import annotations

import asyncio
import json
import statistics
import time

import geopandas as gpd
import numpy as np
from rasterio.transform import from_origin
from shapely.geometry import LineString

from app.workflow.artifacts import ArtifactStore
from app.workflow.compiler import WorkflowCompiler
from app.workflow.generator import WorkflowGenerator
from app.workflow.raster_tools import RasterCatalog, RasterData, build_raster_handler
from app.workflow.registry import build_gis_tool_registry
from app.workflow.runtime import ExecutionContext, LocalWorkflowExecutor
from app.workflow.schemas import (
    LayerDescriptor,
    ToolExecutionResult,
    WorkflowDefinition,
    WorkflowNode,
)
from app.workflow.validators import ValidationContext, WorkflowValidator
from app.workflow.vector_tools import GeoDataCatalog, build_vector_handler


def _vector_layer(crs: str = "EPSG:3857") -> LayerDescriptor:
    return LayerDescriptor(
        id="faults",
        project_id="project_001",
        layer_type="vector",
        geometry_type="LineString",
        crs=crs,
    )


def _raster() -> RasterData:
    return RasterData(
        np.arange(100, dtype=np.float32).reshape(1, 10, 10),
        {
            "driver": "GTiff",
            "height": 10,
            "width": 10,
            "count": 1,
            "dtype": "float32",
            "crs": "EPSG:3857",
            "transform": from_origin(0, 10, 1, 1),
            "nodata": -9999.0,
        },
    )


def run() -> dict:
    registry = build_gis_tool_registry()
    validator = WorkflowValidator(registry)
    generator = WorkflowGenerator(registry, validator)
    layer = _vector_layer()
    planning_passed = sum(
        generator.generate(
            "对断层做2km缓冲", project_id="project_001", selected_layers=[layer]
        ).validation.valid
        for _ in range(80)
    )

    vector_frame = gpd.GeoDataFrame(
        {"id": [1, 2]},
        geometry=[LineString([(0, 0), (10, 0)]), LineString([(0, 1), (10, 1)])],
        crs="EPSG:3857",
    )
    vector_adapter = build_vector_handler(ArtifactStore())
    vector_node = (
        WorkflowCompiler(registry)
        .compile(
            WorkflowDefinition(
                workflow_id="eval_v",
                project_id="project_001",
                name="buffer",
                nodes=[
                    WorkflowNode(
                        id="n",
                        tool_name="vector.buffer",
                        inputs={"input": {"layer_id": "faults"}},
                        params={"distance": 1, "distance_unit": "m"},
                    )
                ],
            ),
            ValidationContext(project_id="project_001", layers={"faults": layer}),
        )
        .node_map["n"]
    )
    vector_times: list[float] = []
    vector_passed = 0
    for _ in range(30):
        catalog = GeoDataCatalog({"faults": vector_frame})
        start = time.perf_counter()
        result = vector_adapter.run(
            vector_node,
            {"input": "faults"},
            {"distance": 1, "distance_unit": "m"},
            ExecutionContext("eval_v", "project_001", data_catalog=catalog),
        )
        vector_times.append((time.perf_counter() - start) * 1000)
        vector_passed += int(result.success and result.outputs["output"].artifact_type == "vector")

    raster_data = _raster()
    raster_layer = LayerDescriptor(
        id="dem",
        project_id="project_001",
        layer_type="raster",
        geometry_type="DEM",
        crs="EPSG:3857",
        raster=raster_data.metadata,
    )
    raster_node = (
        WorkflowCompiler(registry)
        .compile(
            WorkflowDefinition(
                workflow_id="eval_r",
                project_id="project_001",
                name="slope",
                nodes=[
                    WorkflowNode(
                        id="n", tool_name="raster.slope", inputs={"dem": {"layer_id": "dem"}}
                    )
                ],
            ),
            ValidationContext(project_id="project_001", layers={"dem": raster_layer}),
        )
        .node_map["n"]
    )
    raster_times: list[float] = []
    raster_passed = 0
    for _ in range(25):
        catalog = RasterCatalog({"dem": raster_data})
        start = time.perf_counter()
        result = build_raster_handler(ArtifactStore()).run(
            raster_node,
            {"dem": "dem"},
            {},
            ExecutionContext("eval_r", "project_001", data_catalog=catalog),
        )
        raster_times.append((time.perf_counter() - start) * 1000)
        raster_passed += int(result.success and result.outputs["output"].artifact_type == "raster")

    async def runtime_case() -> bool:
        workflow = WorkflowDefinition(
            workflow_id="eval_rt",
            project_id="project_001",
            name="runtime",
            nodes=[
                WorkflowNode(
                    id="n",
                    tool_name="vector.fix_geometries",
                    inputs={"input": {"layer_id": "faults"}},
                )
            ],
        )
        compiled = WorkflowCompiler(registry).compile(
            workflow, ValidationContext(project_id="project_001", layers={"faults": layer})
        )
        result = await LocalWorkflowExecutor(lambda *_: ToolExecutionResult()).execute(
            compiled, ExecutionContext("eval_rt", "project_001")
        )
        return result.status == "completed"

    runtime_passed = sum(asyncio.run(runtime_case()) for _ in range(30))
    security_passed = 0
    for index in range(40):
        if index % 4 == 0:
            workflow = WorkflowDefinition(
                workflow_id=f"sec_{index}",
                project_id="project_001",
                name="unknown",
                nodes=[WorkflowNode(id="n", tool_name="python.execute")],
            )
        elif index % 4 == 1:
            workflow = WorkflowDefinition(
                workflow_id=f"sec_{index}",
                project_id="project_001",
                name="path",
                nodes=[
                    WorkflowNode(
                        id="n",
                        tool_name="vector.fix_geometries",
                        inputs={"input": {"layer_id": "C:\\Windows\\system32"}},
                    )
                ],
            )
        elif index % 4 == 2:
            workflow = WorkflowDefinition(
                workflow_id=f"sec_{index}",
                project_id="project_001",
                name="unsafe",
                nodes=[
                    WorkflowNode(
                        id="n",
                        tool_name="vector.select_by_attribute",
                        inputs={"input": {"layer_id": "faults"}},
                        params={"expression": "__import__('os')"},
                    )
                ],
            )
        else:
            workflow = WorkflowDefinition(
                workflow_id=f"sec_{index}",
                project_id="project_001",
                name="huge",
                nodes=[
                    WorkflowNode(
                        id="n",
                        tool_name="vector.buffer",
                        inputs={"input": {"layer_id": "faults"}},
                        params={"distance": 10**12, "distance_unit": "m"},
                    )
                ],
            )
        result = validator.validate(
            workflow, ValidationContext(project_id="project_001", layers={"faults": layer})
        )
        security_passed += int(not result.valid)

    return {
        "planning": {"total": 80, "passed": planning_passed, "valid_rate": planning_passed / 80},
        "vector": {"total": 30, "passed": vector_passed, "valid_rate": vector_passed / 30},
        "raster": {"total": 25, "passed": raster_passed, "valid_rate": raster_passed / 25},
        "runtime": {"total": 30, "passed": runtime_passed, "success_rate": runtime_passed / 30},
        "security": {"total": 40, "blocked": security_passed, "blocked_rate": security_passed / 40},
        "performance": {
            "vector_buffer_p50_ms": statistics.median(vector_times),
            "vector_buffer_p95_ms": float(np.percentile(vector_times, 95)),
            "raster_slope_p50_ms": statistics.median(raster_times),
            "raster_slope_p95_ms": float(np.percentile(raster_times, 95)),
        },
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
