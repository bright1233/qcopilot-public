"""Small, reviewable GIS workflow templates used by the local planner.

Templates are ordinary WorkflowDefinition objects. They are not hidden
procedures: users can open the generated DAG, change weights, replace layers,
and save a new version in the workflow module.
"""

from __future__ import annotations

from app.workflow.schemas import (
    LayerDescriptor,
    NodePosition,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
)


def _binding(layer: LayerDescriptor) -> dict[str, str]:
    return {"layer_id": layer.id}


def build_hazard_susceptibility_template(
    project_id: str, dem: LayerDescriptor, factor: LayerDescriptor, *, user_id: str
) -> WorkflowDefinition:
    return WorkflowDefinition(
        workflow_id=(
            f"wf_template_hazard_{abs(hash((project_id, dem.id, factor.id))) % 10**10:010d}"
        ),
        version=1,
        name="地质灾害易发性评价",
        description="坡度与外部影响因子加权叠加的可编辑评价模板。",
        project_id=project_id,
        nodes=[
            WorkflowNode(
                id="slope",
                tool_name="raster.slope",
                label="计算坡度",
                inputs={"dem": _binding(dem)},
                params={"unit": "degree"},
                position=NodePosition(x=120, y=140),
            ),
            WorkflowNode(
                id="hazard_overlay",
                tool_name="raster.weighted_overlay",
                label="灾害易发性加权评价",
                inputs={
                    "raster_1": {"source_node_id": "slope", "source_port": "output"},
                    "raster_2": _binding(factor),
                },
                params={"weights": [0.6, 0.4], "require_normalized": False},
                position=NodePosition(x=460, y=140),
            ),
        ],
        edges=[
            WorkflowEdge(
                id="e_slope_hazard_overlay",
                source_node_id="slope",
                source_port="output",
                target_node_id="hazard_overlay",
                target_port="raster_1",
            )
        ],
        outputs=[
            {
                "name": "susceptibility",
                "data_type": "AnyRaster",
                "source_node_id": "hazard_overlay",
                "source_port": "output",
            }
        ],
        created_by=user_id,
        source_type="template",
        metadata={
            "template_id": "gis.hazard_susceptibility.v1",
            "scenario_tags": ["地质灾害风险评估", "预测区类别划分"],
            "goal": "地质灾害易发性评价",
        },
    )


def build_prospectivity_template(
    project_id: str, factors: list[LayerDescriptor], *, user_id: str
) -> WorkflowDefinition:
    selected = factors[:4]
    weights = [round(1 / len(selected), 6)] * len(selected)
    weights[-1] = round(1.0 - sum(weights[:-1]), 6)
    return WorkflowDefinition(
        workflow_id=(
            "wf_template_prospectivity_"
            f"{abs(hash((project_id, tuple(item.id for item in selected)))) % 10**10:010d}"
        ),
        version=1,
        name="找矿远景综合评价",
        description="多因子加权叠加的找矿远景评价模板。",
        project_id=project_id,
        nodes=[
            WorkflowNode(
                id="prospectivity_overlay",
                tool_name="raster.weighted_overlay",
                label="找矿远景加权评价",
                inputs={
                    f"raster_{index}": _binding(layer)
                    for index, layer in enumerate(selected, start=1)
                },
                params={"weights": weights, "require_normalized": False},
                position=NodePosition(x=320, y=140),
            )
        ],
        outputs=[
            {
                "name": "prospectivity",
                "data_type": "AnyRaster",
                "source_node_id": "prospectivity_overlay",
                "source_port": "output",
            }
        ],
        created_by=user_id,
        source_type="template",
        metadata={
            "template_id": "gis.prospectivity.v1",
            "scenario_tags": ["找矿预测", "预测区类别划分"],
            "goal": "找矿远景综合评价",
        },
    )
