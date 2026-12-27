from __future__ import annotations

import re
from dataclasses import dataclass

from app.workflow.registry import GISToolRegistry
from app.workflow.schemas import (
    LayerDescriptor,
    NodeInputBinding,
    NodePosition,
    ValidationResult,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
)
from app.workflow.templates import (
    build_hazard_susceptibility_template,
    build_prospectivity_template,
)
from app.workflow.validators import ValidationContext, WorkflowValidator


@dataclass(frozen=True)
class WorkflowMatch:
    workflow: WorkflowDefinition
    score: float
    reasons: list[str]
    covered_operations: list[str] | None = None
    missing_operations: list[str] | None = None
    order_valid: bool = True


class ExistingWorkflowSearch:
    def __init__(self, workflows: list[WorkflowDefinition] | None = None) -> None:
        self.workflows = list(workflows or [])

    def add(self, workflow: WorkflowDefinition) -> None:
        self.workflows.append(workflow)

    def search(
        self,
        query: str = "",
        *,
        project_id: str | None = None,
        tool_sequence: list[str] | None = None,
        input_type: str | None = None,
        output_type: str | None = None,
    ) -> list[WorkflowMatch]:
        tokens = self._tokens(query)
        requested_tools = set(tool_sequence or [])
        matches: list[WorkflowMatch] = []
        for workflow in self.workflows:
            if project_id and workflow.project_id not in {project_id, "public"}:
                continue
            score = 0.0
            reasons: list[str] = []
            text = (
                f"{workflow.name} {workflow.description} "
                f"{workflow.metadata.get('goal', '')} "
                f"{' '.join(workflow.metadata.get('tags', []))} "
                f"{' '.join(workflow.metadata.get('scenario_tags', []))}"
            ).lower()
            text_tokens = self._tokens(text)
            hits = {token for token in tokens if token in text_tokens or token in text}
            if hits:
                score += min(0.55, 0.1 + 0.08 * len(hits))
                reasons.append("semantic/name/tag match")
            actual_tools = [node.tool_name for node in workflow.nodes]
            if requested_tools and requested_tools.issubset(actual_tools):
                score += 0.35
                reasons.append("tool sequence match")
            if input_type and any(item.data_type == input_type for item in workflow.inputs):
                score += 0.1
                reasons.append("input type match")
            if output_type and any(item.data_type == output_type for item in workflow.outputs):
                score += 0.1
                reasons.append("output type match")
            if score > 0:
                matches.append(
                    WorkflowMatch(workflow=workflow, score=min(score, 1.0), reasons=reasons)
                )
        return sorted(matches, key=lambda item: item.score, reverse=True)

    @staticmethod
    def _tokens(value: str) -> set[str]:
        """Tokenize mixed Chinese/English requests without an external NLP service."""

        normalized = value.lower()
        tokens = {
            token for token in re.findall(r"[a-z0-9_.-]+|[\u4e00-\u9fff]+", normalized) if token
        }
        # Chinese text has no whitespace.  Bigrams and trigrams provide a
        # deterministic recall layer; exact longer phrases are retained too.
        for phrase in re.findall(r"[\u4e00-\u9fff]+", normalized):
            for width in (2, 3, 4):
                tokens.update(
                    phrase[index : index + width] for index in range(len(phrase) - width + 1)
                )
        return tokens


@dataclass(frozen=True)
class WorkflowDraft:
    definition: WorkflowDefinition
    validation: ValidationResult
    reused_workflow_id: str | None = None
    repair_attempts: int = 0


class WorkflowGenerator:
    def __init__(
        self,
        registry: GISToolRegistry,
        validator: WorkflowValidator | None = None,
        search: ExistingWorkflowSearch | None = None,
    ) -> None:
        self.registry = registry
        self.validator = validator or WorkflowValidator(registry)
        self.search = search or ExistingWorkflowSearch()

    def generate(
        self,
        goal: str,
        *,
        project_id: str,
        selected_layers: list[LayerDescriptor] | None = None,
        user_id: str = "system",
        context: ValidationContext | None = None,
    ) -> WorkflowDraft:
        selected_layers = selected_layers or []
        existing = self.search.search(goal, project_id=project_id)
        if existing and existing[0].score >= 0.8:
            definition = existing[0].workflow.model_copy(deep=True)
            validation = self.validator.validate(
                definition,
                context or ValidationContext(project_id=project_id, user_id=user_id),
            )
            return WorkflowDraft(definition, validation, definition.workflow_id)
        definition = self._draft_from_goal(goal, project_id, selected_layers, user_id)
        validation_context = context or ValidationContext(
            project_id=project_id,
            user_id=user_id,
            layers={layer.id: layer for layer in selected_layers},
        )
        validation = self.validator.validate(definition, validation_context)
        return WorkflowDraft(definition, validation)

    def _draft_from_goal(
        self,
        goal: str,
        project_id: str,
        layers: list[LayerDescriptor],
        user_id: str,
    ) -> WorkflowDefinition:
        lower = goal.lower()
        vector_layers = [layer for layer in layers if layer.layer_type == "vector"]
        raster_layers = [layer for layer in layers if layer.layer_type == "raster"]
        nodes: list[WorkflowNode] = []
        edges: list[WorkflowEdge] = []

        def choose_vector(preferred: tuple[str, ...] = ()) -> LayerDescriptor | None:
            if not vector_layers:
                return None
            ranked = sorted(
                vector_layers,
                key=lambda item: (
                    0
                    if any(token in f"{item.name} {item.metadata}".lower() for token in preferred)
                    else 1,
                    item.name,
                ),
            )
            return ranked[0]

        def require_vectors(count: int, message: str) -> list[LayerDescriptor]:
            if len(vector_layers) < count:
                raise ValueError(message)
            return vector_layers[:count]

        def layer_binding(layer: LayerDescriptor) -> dict[str, str]:
            return {"layer_id": layer.id}

        has_slope = any(token in lower for token in ("坡度", "slope"))
        has_clip = any(token in lower for token in ("裁剪", "clip"))
        has_hillshade = any(token in lower for token in ("晕渲", "阴影", "hillshade"))
        has_zonal_statistics = any(
            token in lower
            for token in ("分区统计", "区域统计", "矿权区统计", "zonal statistics", "zonal")
        )
        has_weighted_overlay = any(
            token in lower
            for token in ("加权叠加", "综合评价", "综合指数", "有利区", "weighted overlay")
        )
        has_rasterize = any(token in lower for token in ("栅格化", "栅格烧录", "rasterize"))
        has_proximity = any(
            token in lower for token in ("栅格距离", "距离分析", "邻近距离", "proximity")
        )
        has_idw = any(token in lower for token in ("反距离", "idw", "插值"))
        has_polygonize = any(token in lower for token in ("栅格转面", "栅格面化", "polygonize"))
        if any(token in lower for token in ("地质灾害易发性", "灾害易发性", "易发性评价")):
            dem = next(
                (item for item in raster_layers if item.geometry_type in {None, "DEM"}), None
            )
            if dem is None or len(raster_layers) < 2:
                raise ValueError("地质灾害易发性模板需要 DEM 和至少一个评价因子栅格")
            factor = next(item for item in raster_layers if item.id != dem.id)
            return build_hazard_susceptibility_template(
                project_id, dem, factor, user_id=user_id
            )
        if len(raster_layers) >= 2 and any(
            token in lower for token in ("找矿远景", "找矿预测", "远景评价")
        ):
            return build_prospectivity_template(project_id, raster_layers, user_id=user_id)
        if has_rasterize:
            vector = choose_vector()
            template = raster_layers[0] if raster_layers else None
            if vector is None or template is None:
                raise ValueError("矢量栅格化需要矢量输入和模板栅格")
            nodes.append(
                WorkflowNode(
                    id="rasterize_vector",
                    tool_name="raster.rasterize_vector",
                    label="矢量栅格化",
                    inputs={"vector": layer_binding(vector), "template": layer_binding(template)},
                    params={"default_value": 1, "fill": 0, "all_touched": False},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif has_proximity:
            source = raster_layers[0] if raster_layers else None
            if source is None:
                raise ValueError("栅格距离需要分类栅格输入")
            nodes.append(
                WorkflowNode(
                    id="proximity",
                    tool_name="raster.proximity",
                    label="栅格距离",
                    inputs={"input": layer_binding(source)},
                    params={"target_values": [1]},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif has_idw:
            points = next((item for item in vector_layers if item.geometry_type == "Point"), None)
            template = raster_layers[0] if raster_layers else None
            if points is None or template is None:
                raise ValueError("反距离权重插值需要点图层和模板栅格")
            field_match = re.search(r"(?:字段|field)\s*[=:：]?\s*([\w\u4e00-\u9fff]+)", lower)
            if not field_match:
                raise ValueError("反距离权重插值需要指定数值字段，例如 field=Au")
            nodes.append(
                WorkflowNode(
                    id="idw_interpolation",
                    tool_name="raster.idw_interpolation",
                    label="反距离权重插值",
                    inputs={"points": layer_binding(points), "template": layer_binding(template)},
                    params={"value_field": field_match.group(1), "power": 2, "min_points": 1},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif has_polygonize:
            source = raster_layers[0] if raster_layers else None
            if source is None:
                raise ValueError("栅格转面需要分类栅格输入")
            nodes.append(
                WorkflowNode(
                    id="polygonize",
                    tool_name="raster.polygonize",
                    label="栅格转面",
                    inputs={"input": layer_binding(source)},
                    params={},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif has_zonal_statistics:
            source = raster_layers[0] if raster_layers else None
            zones = next(
                (
                    item
                    for item in vector_layers
                    if item.geometry_type in {"Polygon", "MultiPolygon"}
                ),
                None,
            )
            if source is None or zones is None:
                raise ValueError("分区统计需要栅格输入和 Polygon 分区图层")
            nodes.append(
                WorkflowNode(
                    id="zonal_statistics",
                    tool_name="raster.zonal_statistics",
                    label="分区统计",
                    inputs={
                        "raster": layer_binding(source),
                        "zones": layer_binding(zones),
                    },
                    params={
                        "statistics": ["count", "min", "max", "mean", "sum"],
                        "field_prefix": "r_",
                        "all_touched": False,
                    },
                    position=NodePosition(x=320, y=120),
                )
            )
        elif has_weighted_overlay:
            if len(raster_layers) < 2:
                raise ValueError("多因子加权叠加至少需要两个栅格因子")
            factors = raster_layers[:4]
            weight_match = re.search(
                r"(?:权重|weights?)\s*[=:：]?\s*([0-9.,，\s]+)", lower
            )
            if weight_match:
                weights = [
                    float(item) for item in re.findall(r"\d+(?:\.\d+)?", weight_match.group(1))
                ]
            else:
                weights = [round(1 / len(factors), 6)] * len(factors)
                weights[-1] = round(1.0 - sum(weights[:-1]), 6)
            if len(weights) != len(factors) or not abs(sum(weights) - 1.0) <= 1e-6:
                raise ValueError("加权叠加的权重数量必须与栅格因子一致且总和为 1")
            nodes.append(
                WorkflowNode(
                    id="weighted_overlay",
                    tool_name="raster.weighted_overlay",
                    label="多因子加权叠加",
                    inputs={
                        f"raster_{index}": layer_binding(layer)
                        for index, layer in enumerate(factors, start=1)
                    },
                    params={"weights": weights},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif has_hillshade:
            dem = raster_layers[0] if raster_layers else None
            if dem is None:
                raise ValueError("地形晕渲需要 DEM 栅格输入")
            nodes.append(
                WorkflowNode(
                    id="hillshade",
                    tool_name="raster.hillshade",
                    label="地形晕渲",
                    inputs={"dem": layer_binding(dem)},
                    params={"azimuth": 315, "altitude": 45, "z_factor": 1},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif has_slope and has_clip:
            if not raster_layers:
                raise ValueError("裁剪后计算坡度需要 DEM 栅格输入")
            source = raster_layers[0]
            mask = next(
                (
                    item
                    for item in vector_layers
                    if item.geometry_type in {"Polygon", "MultiPolygon"}
                ),
                None,
            )
            if mask is None:
                raise ValueError("裁剪 DEM 需要 Polygon 掩膜")
            nodes.extend(
                [
                    WorkflowNode(
                        id="clip",
                        tool_name="raster.clip",
                        label="裁剪 DEM",
                        inputs={
                            "input": {"layer_id": source.id},
                            "mask": {"layer_id": mask.id},
                        },
                        params={"crop": True, "all_touched": False},
                        position=NodePosition(x=120, y=120),
                    ),
                    WorkflowNode(
                        id="slope",
                        tool_name="raster.slope",
                        label="计算坡度",
                        inputs={
                            "dem": {
                                "source_node_id": "clip",
                                "source_port": "output",
                            }
                        },
                        params={"unit": "degree"},
                        position=NodePosition(x=430, y=120),
                    ),
                ]
            )
            edges.append(
                WorkflowEdge(
                    id="e_clip_slope",
                    source_node_id="clip",
                    source_port="output",
                    target_node_id="slope",
                    target_port="dem",
                )
            )
        elif has_slope:
            dem = next(
                (layer for layer in raster_layers if layer.geometry_type in {None, "DEM"}), None
            )
            if dem is None:
                raise ValueError("坡度分析需要 DEM 栅格输入")
            nodes.append(
                WorkflowNode(
                    id="slope",
                    tool_name="raster.slope",
                    label="计算坡度",
                    inputs={"dem": {"layer_id": dem.id}},
                    params={"unit": "degree"},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif any(token in lower for token in ("裁剪", "clip")):
            if raster_layers and any(token in lower for token in ("dem", "栅格", "raster")):
                source = raster_layers[0]
                mask = next(
                    (
                        item
                        for item in vector_layers
                        if item.geometry_type in {"Polygon", "MultiPolygon"}
                    ),
                    None,
                )
                if mask is None:
                    raise ValueError("栅格裁剪需要 Polygon 掩膜")
                nodes.append(
                    WorkflowNode(
                        id="clip",
                        tool_name="raster.clip",
                        label="裁剪栅格",
                        inputs={"input": {"layer_id": source.id}, "mask": {"layer_id": mask.id}},
                        params={"crop": True, "all_touched": False},
                        position=NodePosition(x=320, y=120),
                    )
                )
            else:
                source = vector_layers[0] if vector_layers else None
                mask = next(
                    (
                        item
                        for item in vector_layers[1:]
                        if item.geometry_type in {"Polygon", "MultiPolygon"}
                    ),
                    None,
                )
                if source is None or mask is None:
                    raise ValueError("矢量裁剪需要输入图层和 Polygon 掩膜")
                nodes.append(
                    WorkflowNode(
                        id="clip",
                        tool_name="vector.clip",
                        label="裁剪矢量",
                        inputs={"input": {"layer_id": source.id}, "mask": {"layer_id": mask.id}},
                        position=NodePosition(x=320, y=120),
                    )
                )
        elif any(token in lower for token in ("缓冲", "buffer")):
            source = choose_vector(("断层", "fault", "线"))
            if source is None:
                raise ValueError("缓冲分析需要矢量输入")
            distance_match = re.search(r"(\d+(?:\.\d+)?)\s*(km|公里|m|米)?", lower)
            distance = float(distance_match.group(1)) if distance_match else 1000.0
            unit = distance_match.group(2) if distance_match and distance_match.group(2) else "m"
            if unit in {"km", "公里"}:
                distance *= 1000
                unit = "m"
            buffer_input = {"layer_id": source.id}
            if CRSPolicyForGenerator.requires_reproject(source, unit):
                nodes.append(
                    WorkflowNode(
                        id="reproject",
                        tool_name="vector.reproject",
                        label="重投影",
                        inputs={"input": {"layer_id": source.id}},
                        params={"target_crs": "EPSG:3857"},
                        position=NodePosition(x=100, y=120),
                    )
                )
                buffer_input = {"source_node_id": "reproject", "source_port": "output"}
                edges.append(
                    WorkflowEdge(
                        id="e_reproject_buffer",
                        source_node_id="reproject",
                        source_port="output",
                        target_node_id="buffer",
                        target_port="input",
                    )
                )
            nodes.append(
                WorkflowNode(
                    id="buffer",
                    tool_name="vector.buffer",
                    label="生成缓冲区",
                    inputs={"input": buffer_input},
                    params={
                        "distance": distance,
                        "distance_unit": unit,
                        "segments": 8,
                        "dissolve": False,
                    },
                    position=NodePosition(x=360, y=120),
                )
            )
            if (
                any(token in lower for token in ("au", "异常", "求交", "相交"))
                and len(vector_layers) >= 2
            ):
                geochem = choose_vector(("地球化学", "geochem", "au", "异常"))
                if geochem is None or geochem.id == source.id:
                    geochem = next((item for item in vector_layers if item.id != source.id), None)
                if geochem is None:
                    geochem = source
                nodes.append(
                    WorkflowNode(
                        id="select_au",
                        tool_name="vector.select_by_attribute",
                        label="筛选 Au 异常",
                        inputs={"input": {"layer_id": geochem.id}},
                        params={"expression": "Au > 100"},
                        position=NodePosition(x=360, y=300),
                    )
                )
                nodes.append(
                    WorkflowNode(
                        id="intersection",
                        tool_name="vector.intersection",
                        label="求交结果",
                        position=NodePosition(x=640, y=210),
                    )
                )
                edges.extend(
                    [
                        WorkflowEdge(
                            id="e_buffer_intersection",
                            source_node_id="buffer",
                            source_port="output",
                            target_node_id="intersection",
                            target_port="left",
                        ),
                        WorkflowEdge(
                            id="e_select_intersection",
                            source_node_id="select_au",
                            source_port="output",
                            target_node_id="intersection",
                            target_port="right",
                        ),
                    ]
                )
        elif any(token in lower for token in ("相交", "求交", "叠加", "intersection", "overlay")):
            left, right = require_vectors(2, "相交分析需要两个矢量输入图层")
            nodes.append(
                WorkflowNode(
                    id="intersection",
                    tool_name="vector.intersection",
                    label="空间相交",
                    inputs={"left": layer_binding(left), "right": layer_binding(right)},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif any(token in lower for token in ("合并", "union", "拼接")):
            left, right = require_vectors(2, "合并分析需要两个矢量输入图层")
            nodes.append(
                WorkflowNode(
                    id="union",
                    tool_name="vector.union",
                    label="合并图层",
                    inputs={"left": layer_binding(left), "right": layer_binding(right)},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif any(token in lower for token in ("差集", "difference", "排除")):
            left, right = require_vectors(2, "差集分析需要两个矢量输入图层")
            nodes.append(
                WorkflowNode(
                    id="difference",
                    tool_name="vector.difference",
                    label="差集分析",
                    inputs={"left": layer_binding(left), "right": layer_binding(right)},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif any(token in lower for token in ("融合", "dissolve", "聚合")):
            source = choose_vector()
            if source is None:
                raise ValueError("融合分析需要矢量输入图层")
            field_match = re.search(r"(?:字段|field)\s*[=:：]?\s*([\w\u4e00-\u9fff]+)", lower)
            nodes.append(
                WorkflowNode(
                    id="dissolve",
                    tool_name="vector.dissolve",
                    label="融合要素",
                    inputs={"input": layer_binding(source)},
                    params={"by_field": field_match.group(1)} if field_match else {},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif any(
            token in lower for token in ("属性筛选", "按属性", "attribute", "异常提取")
        ) or bool(re.search(r"[A-Za-z_][\w]*\s*(>=|<=|!=|=|>|<)\s*-?\d+(?:\.\d+)?", lower)):
            source = choose_vector(("地球化学", "geochem", "au", "异常"))
            if source is None:
                raise ValueError("属性筛选需要矢量输入图层")
            expression_match = re.search(
                r"([A-Za-z_][\w]*)\s*(>=|<=|!=|=|>|<)\s*(-?\d+(?:\.\d+)?)", lower
            )
            if not expression_match:
                raise ValueError("属性筛选需要明确字段和条件，例如 Au > 100")
            expression = " ".join(expression_match.groups())
            nodes.append(
                WorkflowNode(
                    id="select_attribute",
                    tool_name="vector.select_by_attribute",
                    label="属性筛选",
                    inputs={"input": layer_binding(source)},
                    params={"expression": expression},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif any(
            token in lower for token in ("空间筛选", "按位置", "within", "contains", "touches")
        ):
            source, mask = require_vectors(2, "空间筛选需要输入图层和空间掩膜图层")
            polygon = next(
                (
                    item
                    for item in vector_layers
                    if item.geometry_type in {"Polygon", "MultiPolygon"}
                ),
                mask,
            )
            predicate = next(
                (
                    item
                    for item in ("within", "contains", "touches", "crosses", "intersects")
                    if item in lower
                ),
                "intersects",
            )
            nodes.append(
                WorkflowNode(
                    id="select_location",
                    tool_name="vector.select_by_location",
                    label="空间筛选",
                    inputs={"input": layer_binding(source), "mask": layer_binding(polygon)},
                    params={"predicate": predicate},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif any(token in lower for token in ("坡向", "aspect")):
            dem = next(
                (layer for layer in raster_layers if layer.geometry_type in {None, "DEM"}), None
            )
            if dem is None:
                raise ValueError("坡向分析需要 DEM 栅格输入")
            nodes.append(
                WorkflowNode(
                    id="aspect",
                    tool_name="raster.aspect",
                    label="计算坡向",
                    inputs={"dem": layer_binding(dem)},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif any(token in lower for token in ("栅格统计", "栅格统计量", "raster statistics")):
            source = raster_layers[0] if raster_layers else None
            if source is None:
                raise ValueError("栅格统计需要栅格输入图层")
            nodes.append(
                WorkflowNode(
                    id="raster_statistics",
                    tool_name="raster.statistics",
                    label="栅格统计",
                    inputs={"input": layer_binding(source)},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif any(token in lower for token in ("栅格计算", "栅格代数", "raster calculator")):
            source = raster_layers[0] if raster_layers else None
            if source is None:
                raise ValueError("栅格计算需要栅格输入图层")
            expression = re.search(r"(?:表达式|expression)\s*[=:：]?\s*(.+)$", lower)
            nodes.append(
                WorkflowNode(
                    id="raster_calculate",
                    tool_name="raster.calculate",
                    label="栅格计算",
                    inputs={"input": layer_binding(source)},
                    params={"expression": expression.group(1).strip() if expression else "x"},
                    position=NodePosition(x=320, y=120),
                )
            )
        elif any(token in lower for token in ("重分类", "重分类栅格", "reclassify")):
            source = raster_layers[0] if raster_layers else None
            if source is None:
                raise ValueError("栅格重分类需要栅格输入图层")
            nodes.append(
                WorkflowNode(
                    id="raster_reclassify",
                    tool_name="raster.reclassify",
                    label="栅格重分类",
                    inputs={"input": layer_binding(source)},
                    position=NodePosition(x=320, y=120),
                )
            )
        else:
            raise ValueError("当前目标无法映射到已注册 GIS Workflow Tool")
        output_node = nodes[-1]
        output_definition = self.registry.get(output_node.tool_name).output_ports[0]
        return WorkflowDefinition(
            workflow_id=f"wf_ai_{abs(hash((project_id, goal))) % 10**10:010d}",
            version=1,
            name=goal[:80],
            description=f"由受控 GIS Tool Registry 生成：{goal}",
            project_id=project_id,
            nodes=nodes,
            edges=edges,
            outputs=[
                {
                    "name": "result",
                    "data_type": output_definition.data_type,
                    "source_node_id": output_node.id,
                    "source_port": "output",
                }
            ],
            created_by=user_id,
            source_type="ai_generated",
            metadata={"goal": goal, "tags": ["ai_generated", "gis"]},
        )


class CRSPolicyForGenerator:
    @staticmethod
    def requires_reproject(layer: LayerDescriptor, unit: str) -> bool:
        return unit in {"m", "km"} and bool(
            layer.crs and layer.crs.upper().startswith(("EPSG:4", "EPSG:6"))
        )


class WorkflowRepair:
    def __init__(self, validator: WorkflowValidator, max_attempts: int = 2) -> None:
        self.validator = validator
        self.max_attempts = min(max(max_attempts, 0), 2)

    def repair(
        self,
        workflow: WorkflowDefinition,
        validation: ValidationResult,
        context: ValidationContext,
    ) -> WorkflowDraft:
        current = workflow.model_copy(deep=True)
        attempts = 0
        while attempts < self.max_attempts and not validation.valid:
            attempts += 1
            codes = {issue.code for issue in validation.issues}
            if "CRS_REPROJECT_REQUIRED" in codes and not any(
                node.tool_name == "vector.reproject" for node in current.nodes
            ):
                current = self._insert_reproject(current, context)
            else:
                break
            validation = self.validator.validate(current, context)
        return WorkflowDraft(current, validation, repair_attempts=attempts)

    @staticmethod
    def _insert_reproject(
        workflow: WorkflowDefinition, context: ValidationContext
    ) -> WorkflowDefinition:
        target = next(node for node in workflow.nodes if node.tool_name == "vector.buffer")
        binding = target.inputs.get("input")
        if binding is not None:
            binding = NodeInputBinding.model_validate(binding)
        if not binding or not binding.layer_id:
            return workflow
        source_id = binding.layer_id
        reproject = WorkflowNode(
            id="reproject_auto",
            tool_name="vector.reproject",
            label="显式重投影",
            inputs={"input": {"layer_id": source_id}},
            params={"target_crs": "EPSG:3857"},
        )
        # Replace the mapping as a whole so Pydantic validates the nested
        # ``NodeInputBinding`` instead of leaving a raw dict in the model.
        target.inputs = {
            **target.inputs,
            "input": NodeInputBinding(source_node_id=reproject.id, source_port="output"),
        }
        workflow.nodes.insert(0, reproject)
        workflow.edges.append(
            WorkflowEdge(
                id="e_reproject_auto",
                source_node_id=reproject.id,
                source_port="output",
                target_node_id=target.id,
                target_port="input",
            )
        )
        return workflow
