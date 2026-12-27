"""Unified workflow planning service.

The planner has exactly two sources of a GIS DAG:

1. a published workflow that can be safely rebound to the current project;
2. a structured LLM proposal compiled against the registered GIS tool catalog.

Both paths return the same editable ``WorkflowDefinition`` and pass through the
same validator.  This module deliberately does not execute a workflow.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field

from app.core.config import Settings, get_settings
from app.llm.exceptions import LLMError
from app.llm.gateway import LLMGateway, llm_gateway
from app.llm.models import LLMMessage, LLMRequest
from app.prompts.registry import prompt_registry
from app.workflow.generator import ExistingWorkflowSearch, WorkflowGenerator, WorkflowMatch
from app.workflow.registry import port_compatible
from app.workflow.schemas import (
    LayerDescriptor,
    NodeInputBinding,
    NodePosition,
    StrictModel,
    ValidationResult,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
    WorkflowOutput,
)
from app.workflow.validators import ValidationContext


class WorkflowPlanStep(StrictModel):
    id: str = Field(min_length=1, max_length=64)
    tool_name: str = Field(min_length=1, max_length=128)
    tool_version: str = Field(default="v1", min_length=1, max_length=32)
    label: str = ""
    inputs: dict[str, str] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)


class WorkflowPlanIR(StrictModel):
    summary: str = ""
    steps: list[WorkflowPlanStep] = Field(min_length=1, max_length=64)
    outputs: list[str] = Field(default_factory=list, max_length=16)
    assumptions: list[str] = Field(default_factory=list, max_length=32)
    questions: list[str] = Field(default_factory=list, max_length=32)


class TaskOperation(StrictModel):
    """A normalized operation extracted from a user's GIS request."""

    key: str = Field(min_length=1, max_length=64)
    tool_names: list[str] = Field(min_length=1, max_length=8)
    order: int = Field(ge=1)


class TaskSpec(StrictModel):
    """Small, deterministic planning contract used before workflow search."""

    goal: str = Field(min_length=1, max_length=4000)
    operations: list[TaskOperation] = Field(default_factory=list, max_length=32)
    input_roles: list[str] = Field(default_factory=list, max_length=16)
    required_parameters: list[str] = Field(default_factory=list, max_length=32)
    unresolved: list[str] = Field(default_factory=list, max_length=32)


class WorkflowPlanningCandidate(StrictModel):
    workflow_id: str
    version: int
    name: str
    score: float
    reasons: list[str] = Field(default_factory=list)
    usable: bool = False
    validation_errors: list[str] = Field(default_factory=list)
    covered_operations: list[str] = Field(default_factory=list)
    missing_operations: list[str] = Field(default_factory=list)
    coverage_score: float = Field(default=0, ge=0, le=1)


PlanningSource = Literal["reused", "generated"]
PlanningStatus = Literal["ready", "needs_input", "ambiguous", "unsupported"]


class WorkflowPlanningResult(StrictModel):
    status: PlanningStatus
    source: PlanningSource | None = None
    workflow: WorkflowDefinition | None = None
    validation: ValidationResult | None = None
    candidates: list[WorkflowPlanningCandidate] = Field(default_factory=list)
    selected_workflow_id: str | None = None
    selected_workflow_version: int | None = None
    missing_inputs: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    message: str = ""
    planning_engine: str = "published_workflow_search"
    repair_attempts: int = 0
    planning_audit_id: str | None = None

    @property
    def definition(self) -> WorkflowDefinition | None:
        return self.workflow


class WorkflowPlanningService:
    """Plan workflows for both the API workbench and the copilot tool path."""

    def __init__(
        self,
        workflow_service: Any,
        gateway: LLMGateway | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.service = workflow_service
        self.gateway = gateway or llm_gateway
        self.settings = settings or get_settings()

    def _published_records(self, project_id: str) -> list[dict[str, Any]]:
        # Published templates can be scoped to the current project or to the
        # shared public catalog.  Query both scopes and deduplicate by the
        # immutable workflow/version key so a public record is not hidden by
        # an instance-local cache entry.
        records = [
            *self.service.list_records(project_id),
            *self.service.list_records("public"),
        ]
        published: dict[tuple[str, int], dict[str, Any]] = {}
        for item in records:
            if item.get("status") != "published":
                continue
            definition = item.get("definition")
            if not isinstance(definition, WorkflowDefinition):
                continue
            if (
                definition.project_id not in {project_id, "public"}
                and str(definition.metadata.get("visibility", "private")).lower() != "public"
            ):
                continue
            published.setdefault((definition.workflow_id, definition.version), item)
        return list(published.values())

    @staticmethod
    def _tool_tokens(goal: str) -> list[str]:
        return re.findall(r"[\w\u4e00-\u9fff]+", goal.lower())

    @classmethod
    def _extract_task_spec(
        cls, goal: str, selected_layers: list[LayerDescriptor] | None = None
    ) -> TaskSpec:
        """Extract only high-confidence GIS operations.

        This is intentionally deterministic.  It supplies a conservative
        coverage contract for reuse; the LLM remains responsible for planning
        when the request contains operations that are not in this alias table.
        """

        lower = goal.lower()
        has_raster = any(item.layer_type == "raster" for item in selected_layers or [])
        aliases: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = [
            ("clip", ("裁剪", "裁切", "clip"), ("raster.clip", "vector.clip")),
            ("slope", ("坡度", "slope"), ("raster.slope",)),
            ("aspect", ("坡向", "aspect"), ("raster.aspect",)),
            ("hillshade", ("阴影", "晕渲", "hillshade"), ("raster.hillshade",)),
            ("normalize", ("归一化", "标准化", "normalize"), ("raster.normalize",)),
            ("focal_statistics", ("邻域统计", "滑动窗口", "focal"), ("raster.focal_statistics",)),
            ("fill_nodata", ("填充nodata", "填充空值", "fillnodata"), ("raster.fill_nodata",)),
            ("mosaic", ("镶嵌", "拼接", "mosaic"), ("raster.mosaic",)),
            ("stack_bands", ("波段堆叠", "波段合成", "stack bands"), ("raster.stack_bands",)),
            ("curvature", ("曲率", "curvature"), ("raster.curvature",)),
            ("tpi", ("地形位置指数", "tpi"), ("raster.tpi",)),
            ("tri", ("地形起伏指数", "tri"), ("raster.tri",)),
            ("roughness", ("粗糙度", "roughness"), ("raster.roughness",)),
            ("idw", ("反距离权重插值", "idw"), ("raster.idw_interpolation",)),
            (
                "nearest_interpolation",
                ("最近邻插值", "nearest interpolation"),
                ("raster.nearest_interpolation",),
            ),
            (
                "tin_interpolation",
                ("tin插值", "线性三角网插值", "tin interpolation"),
                ("raster.tin_interpolation",),
            ),
            (
                "rbf_interpolation",
                ("径向基函数插值", "薄板样条插值", "rbf interpolation"),
                ("raster.rbf_interpolation",),
            ),
            ("fill_sinks", ("洼地填充", "填洼", "fill sinks"), ("raster.fill_sinks",)),
            (
                "flow_direction_d8",
                ("d8流向", "流向分析", "flow direction"),
                ("raster.flow_direction_d8",),
            ),
            (
                "flow_accumulation",
                ("流量累积", "汇流累积", "flow accumulation"),
                ("raster.flow_accumulation",),
            ),
            ("buffer", ("缓冲", "buffer"), ("vector.buffer",)),
            ("centroids", ("质心", "centroid"), ("vector.centroids",)),
            ("convex_hull", ("凸包", "convex hull"), ("vector.convex_hull",)),
            ("polygon_to_line", ("面转线", "polygon to line"), ("vector.polygon_to_line",)),
            (
                "points_along_lines",
                ("沿线生成点", "沿线采样", "points along lines"),
                ("vector.points_along_lines",),
            ),
            (
                "minimum_bounding_geometry",
                ("最小外接几何", "最小外接矩形", "minimum bounding geometry"),
                ("vector.minimum_bounding_geometry",),
            ),
            ("voronoi", ("泰森多边形", "voronoi"), ("vector.voronoi",)),
            ("mean_center", ("平均中心", "mean center"), ("vector.mean_center",)),
            ("central_feature", ("中心要素", "central feature"), ("vector.central_feature",)),
            (
                "standard_deviation_ellipse",
                ("标准差椭圆", "standard deviation ellipse"),
                ("vector.standard_deviation_ellipse",),
            ),
            (
                "nearest_neighbor_index",
                ("平均最近邻", "最近邻指数", "nearest neighbor index"),
                ("vector.nearest_neighbor_index",),
            ),
            (
                "network_shortest_path",
                ("网络最短路径", "最短路径", "shortest path"),
                ("vector.network_shortest_path",),
            ),
            (
                "network_service_area",
                ("网络服务区", "可达范围", "service area"),
                ("vector.network_service_area",),
            ),
            ("simplify", ("简化", "simplify"), ("vector.simplify",)),
            ("triangulate", ("三角剖分", "delaunay", "triangulate"), ("vector.triangulate",)),
            ("intersection", ("求交", "相交", "intersection"), ("vector.intersection",)),
            ("union", ("联合", "合并", "union"), ("vector.union",)),
            (
                "reproject",
                ("重投影", "投影转换", "reproject"),
                ("raster.reproject", "vector.reproject"),
            ),
            ("reclassify", ("重分类", "重分级", "reclassify"), ("raster.reclassify",)),
        ]
        found: list[tuple[int, TaskOperation]] = []
        for key, words, tools in aliases:
            positions = [lower.find(word) for word in words if lower.find(word) >= 0]
            if not positions:
                continue
            selected_tools = tools
            if key == "clip":
                selected_tools = ("raster.clip",) if has_raster else ("vector.clip",)
            found.append(
                (min(positions), TaskOperation(key=key, tool_names=list(selected_tools), order=1))
            )
        found.sort(key=lambda item: item[0])
        operations = [
            item[1].model_copy(update={"order": index}) for index, item in enumerate(found, 1)
        ]

        input_roles: list[str] = []
        if has_raster or any(word in lower for word in ("dem", "栅格", "高程", "elevation")):
            input_roles.append("raster")
        if any(word in lower for word in ("掩膜", "研究区", "边界", "mask", "boundary")):
            input_roles.append("polygon_mask")
        if any(word in lower for word in ("断层", "fault")):
            input_roles.append("faults")

        required_parameters: list[str] = []
        if any(item.key == "buffer" for item in operations) and not re.search(
            r"\d+(?:\.\d+)?\s*(?:公里|千米|km|米|m)?", lower
        ):
            required_parameters.append("distance")
        unresolved: list[str] = []
        if not operations:
            unresolved.append("无法从请求中识别已注册的空间分析操作")
        return TaskSpec(
            goal=goal,
            operations=operations,
            input_roles=input_roles,
            required_parameters=required_parameters,
            unresolved=unresolved,
        )

    @staticmethod
    def _coverage(
        spec: TaskSpec, workflow: WorkflowDefinition
    ) -> tuple[list[str], list[str], bool, float]:
        actual = [node.tool_name for node in workflow.nodes]
        covered: list[str] = []
        missing: list[str] = []
        positions: list[int] = []
        for operation in spec.operations:
            position = next(
                (
                    index
                    for index, tool_name in enumerate(actual)
                    if tool_name in operation.tool_names
                ),
                None,
            )
            if position is None:
                missing.append(operation.key)
                continue
            covered.append(operation.key)
            positions.append(position)
        order_valid = positions == sorted(positions)
        if not spec.operations:
            score = 0.0
        else:
            operation_score = len(covered) / len(spec.operations)
            score = operation_score * 0.75 + (0.25 if order_valid else 0.0)
        return covered, missing, order_valid, min(score, 1.0)

    @classmethod
    def _enrich_match(cls, match: WorkflowMatch, spec: TaskSpec) -> WorkflowMatch:
        covered, missing, order_valid, coverage_score = cls._coverage(spec, match.workflow)
        reasons = list(match.reasons)
        if covered:
            reasons.append(f"覆盖操作：{'、'.join(covered)}")
        if missing:
            reasons.append(f"未覆盖操作：{'、'.join(missing)}")
        if not order_valid and len(covered) > 1:
            reasons.append("操作顺序与用户请求不一致")
        return WorkflowMatch(
            workflow=match.workflow,
            score=min(1.0, 0.4 * match.score + 0.6 * coverage_score),
            reasons=reasons,
            covered_operations=covered,
            missing_operations=missing,
            order_valid=order_valid,
        )

    def _candidate_matches(
        self,
        goal: str,
        project_id: str,
        selected_layers: list[LayerDescriptor],
        permissions: set[str] | None,
        preferred_workflow_id: str | None = None,
    ) -> list[tuple[WorkflowMatch, WorkflowDefinition, ValidationResult]]:
        records = self._published_records(project_id)
        search = self.service.search.__class__([item["definition"] for item in records])
        spec = self._extract_task_spec(goal, selected_layers)
        # ExistingWorkflowSearch accepts a concrete required sequence.  When
        # an operation has vector/raster alternatives, leave that operation to
        # the coverage pass instead of requiring both alternatives at once.
        requested_tools = list(
            dict.fromkeys(
                operation.tool_names[0]
                for operation in spec.operations
                if len(operation.tool_names) == 1
            )
        )
        matches = search.search(
            goal,
            project_id=project_id,
            tool_sequence=requested_tools,
        )
        if not matches and requested_tools:
            matches = search.search(
                "",
                project_id=project_id,
                tool_sequence=requested_tools,
            )
        if preferred_workflow_id and not any(
            item.workflow.workflow_id == preferred_workflow_id for item in matches
        ):
            selected = next(
                (
                    item["definition"]
                    for item in records
                    if item["definition"].workflow_id == preferred_workflow_id
                ),
                None,
            )
            if selected is not None:
                matches.insert(
                    0,
                    WorkflowMatch(
                        workflow=selected,
                        score=1.0,
                        reasons=["用户指定已发布工作流"],
                    ),
                )
        result: list[tuple[WorkflowMatch, WorkflowDefinition, ValidationResult]] = []
        context = ValidationContext(
            project_id=project_id,
            user_id="planner",
            layers={item.id: item for item in selected_layers},
            permissions=permissions
            if permissions is not None
            else {"gis.vector.execute", "gis.raster.execute"},
        )
        for match in matches:
            match = self._enrich_match(match, spec)
            rebound = self._rebind(match.workflow, selected_layers, project_id=project_id)
            validation = self.service.validator.validate(rebound, context)
            result.append((match, rebound, validation))
        return result

    @staticmethod
    def _infer_tool_sequence(
        goal: str, selected_layers: list[LayerDescriptor] | None = None
    ) -> list[str]:
        lower = goal.lower()
        has_raster = any(item.layer_type == "raster" for item in selected_layers or [])
        aliases = {
            "裁剪": "raster.clip" if has_raster else "vector.clip",
            "clip": "raster.clip" if has_raster else "vector.clip",
            "坡度": "raster.slope",
            "slope": "raster.slope",
            "坡向": "raster.aspect",
            "aspect": "raster.aspect",
            "归一化": "raster.normalize",
            "标准化": "raster.normalize",
            "normalize": "raster.normalize",
            "邻域统计": "raster.focal_statistics",
            "滑动窗口": "raster.focal_statistics",
            "focal": "raster.focal_statistics",
            "填充nodata": "raster.fill_nodata",
            "填充空值": "raster.fill_nodata",
            "fillnodata": "raster.fill_nodata",
            "镶嵌": "raster.mosaic",
            "拼接": "raster.mosaic",
            "mosaic": "raster.mosaic",
            "波段堆叠": "raster.stack_bands",
            "波段合成": "raster.stack_bands",
            "stack bands": "raster.stack_bands",
            "曲率": "raster.curvature",
            "curvature": "raster.curvature",
            "地形位置指数": "raster.tpi",
            "tpi": "raster.tpi",
            "地形起伏指数": "raster.tri",
            "tri": "raster.tri",
            "粗糙度": "raster.roughness",
            "roughness": "raster.roughness",
            "缓冲": "vector.buffer",
            "buffer": "vector.buffer",
            "质心": "vector.centroids",
            "centroid": "vector.centroids",
            "凸包": "vector.convex_hull",
            "convex hull": "vector.convex_hull",
            "面转线": "vector.polygon_to_line",
            "polygon to line": "vector.polygon_to_line",
            "沿线生成点": "vector.points_along_lines",
            "沿线采样": "vector.points_along_lines",
            "points along lines": "vector.points_along_lines",
            "最小外接几何": "vector.minimum_bounding_geometry",
            "最小外接矩形": "vector.minimum_bounding_geometry",
            "minimum bounding geometry": "vector.minimum_bounding_geometry",
            "泰森多边形": "vector.voronoi",
            "voronoi": "vector.voronoi",
            "平均中心": "vector.mean_center",
            "mean center": "vector.mean_center",
            "中心要素": "vector.central_feature",
            "central feature": "vector.central_feature",
            "标准差椭圆": "vector.standard_deviation_ellipse",
            "standard deviation ellipse": "vector.standard_deviation_ellipse",
            "平均最近邻": "vector.nearest_neighbor_index",
            "最近邻指数": "vector.nearest_neighbor_index",
            "nearest neighbor index": "vector.nearest_neighbor_index",
            "网络最短路径": "vector.network_shortest_path",
            "最短路径": "vector.network_shortest_path",
            "shortest path": "vector.network_shortest_path",
            "网络服务区": "vector.network_service_area",
            "可达范围": "vector.network_service_area",
            "service area": "vector.network_service_area",
            "反距离权重插值": "raster.idw_interpolation",
            "idw": "raster.idw_interpolation",
            "最近邻插值": "raster.nearest_interpolation",
            "nearest interpolation": "raster.nearest_interpolation",
            "tin插值": "raster.tin_interpolation",
            "线性三角网插值": "raster.tin_interpolation",
            "tin interpolation": "raster.tin_interpolation",
            "径向基函数插值": "raster.rbf_interpolation",
            "薄板样条插值": "raster.rbf_interpolation",
            "rbf interpolation": "raster.rbf_interpolation",
            "洼地填充": "raster.fill_sinks",
            "填洼": "raster.fill_sinks",
            "fill sinks": "raster.fill_sinks",
            "d8流向": "raster.flow_direction_d8",
            "流向分析": "raster.flow_direction_d8",
            "flow direction": "raster.flow_direction_d8",
            "流量累积": "raster.flow_accumulation",
            "汇流累积": "raster.flow_accumulation",
            "flow accumulation": "raster.flow_accumulation",
            "简化": "vector.simplify",
            "simplify": "vector.simplify",
            "三角剖分": "vector.triangulate",
            "delaunay": "vector.triangulate",
            "triangulate": "vector.triangulate",
            "求交": "vector.intersection",
            "相交": "vector.intersection",
            "intersection": "vector.intersection",
            "联合": "vector.union",
            "合并": "vector.union",
            "union": "vector.union",
            "重投影": "raster.reproject",
            "reproject": "raster.reproject",
            "重分类": "raster.reclassify",
            "reclassify": "raster.reclassify",
        }
        inferred = [tool for token, tool in aliases.items() if token in lower]
        return list(dict.fromkeys(inferred))

    def _rebind(
        self,
        workflow: WorkflowDefinition,
        selected_layers: list[LayerDescriptor],
        *,
        project_id: str,
    ) -> WorkflowDefinition:
        """Rebind copied workflow inputs only when the type is unambiguous."""

        selected = {item.id: item for item in selected_layers}
        available = list(selected.values())
        nodes: list[WorkflowNode] = []
        for node in workflow.nodes:
            inputs = dict(node.inputs)
            try:
                tool = self.service.registry.get(node.tool_name, node.tool_version)
            except Exception:
                # A composed workflow is validated/expanded by the service;
                # its child ports are not part of the GIS tool registry.
                nodes.append(node)
                continue
            ports = {port.name: port for port in tool.input_ports}
            for name, raw in inputs.items():
                binding = NodeInputBinding.model_validate(raw)
                if not binding.layer_id or binding.layer_id in selected:
                    continue
                port = ports.get(name)
                candidates = [
                    item
                    for item in available
                    if port is None or port_compatible(self._layer_port_type(item), port.data_type)
                ]
                if len(candidates) == 1:
                    inputs[name] = NodeInputBinding(layer_id=candidates[0].id)
            nodes.append(node.model_copy(update={"inputs": inputs}))
        metadata = dict(workflow.metadata)
        metadata["planning_source"] = "reused"
        return workflow.model_copy(
            update={"project_id": project_id, "nodes": nodes, "metadata": metadata}
        )

    @staticmethod
    def _layer_port_type(layer: LayerDescriptor) -> str:
        if layer.layer_type == "vector":
            return layer.geometry_type or "VectorLayer"
        if layer.layer_type == "raster":
            return layer.geometry_type or "RasterLayer"
        if layer.layer_type == "table":
            return "Table"
        return "File"

    def _copy_as_draft(
        self,
        definition: WorkflowDefinition,
        *,
        user_id: str,
        source_id: str,
        source_version: int,
    ) -> WorkflowDefinition:
        metadata = dict(definition.metadata)
        metadata.update(
            {
                "planning_source": "reused",
                "source_workflow_id": source_id,
                "source_workflow_version": source_version,
            }
        )
        return definition.model_copy(
            deep=True,
            update={
                "workflow_id": f"workflow_{uuid4().hex[:16]}",
                "version": 1,
                "name": f"{definition.name}（规划副本）",
                "created_by": user_id,
                "source_type": "template",
                "metadata": metadata,
            },
        )

    def _catalog(self, project_id: str, permissions: set[str] | None) -> list[dict[str, Any]]:
        values: list[dict[str, Any]] = []
        for tool in self.service.registry.list(enabled_only=True):
            required = set(tool.required_permissions)
            if (
                permissions is not None
                and "*" not in permissions
                and not required.issubset(permissions)
            ):
                continue
            # Keep the model's contract small and executable metadata private.
            values.append(
                {
                    "name": tool.name,
                    "version": tool.version,
                    "label": tool.label,
                    "description": tool.description,
                    "category": tool.category,
                    "scenario_tags": tool.scenario_tags,
                    "input_ports": [item.model_dump(mode="json") for item in tool.input_ports],
                    "output_ports": [item.model_dump(mode="json") for item in tool.output_ports],
                    "parameter_schema": tool.parameter_schema,
                    "supported_geometry_types": tool.supported_geometry_types,
                    "supported_crs_modes": tool.supported_crs_modes,
                    "risk_level": tool.risk_level,
                    "side_effect_level": tool.side_effect_level,
                    "required_permissions": tool.required_permissions,
                    "tags": tool.tags,
                }
            )
        return values

    @staticmethod
    def _safe_layer_payload(layer: LayerDescriptor) -> dict[str, Any]:
        value = layer.model_dump(mode="json")
        value.pop("storage_uri", None)
        metadata = value.get("metadata")
        if isinstance(metadata, dict):
            value["metadata"] = {
                key: item
                for key, item in metadata.items()
                if key
                not in {
                    "storage_uri",
                    "feature_endpoint",
                    "raster_endpoint",
                    "connection_ref",
                    "asset_path",
                    "filename",
                }
            }
        return value

    async def _llm_ir(
        self,
        goal: str,
        project_id: str,
        selected_layers: list[LayerDescriptor],
        permissions: set[str] | None,
        conversation_id: str | None,
        planning_request_id: str | None = None,
        repair_feedback: str | None = None,
    ) -> WorkflowPlanIR:
        from app.agent.harness import StructuredLLMHarness, canonical_digest

        catalog = self._catalog(project_id, permissions)
        layers = [self._safe_layer_payload(item) for item in selected_layers]
        repair_instruction = (
            "\n上一轮规划校验失败，请仅针对以下错误修正并重新输出完整 DAG：" + repair_feedback
            if repair_feedback
            else ""
        )
        request = LLMRequest(
            role="planner",
            project_id=project_id,
            conversation_id=conversation_id,
            messages=[
                LLMMessage(
                    role="system",
                    content=(
                        prompt_registry.get("workflow_generate")
                        + "\n你是 GIS 工作流规划器。只能使用提供的工具目录和图层。"
                        "返回步骤 DAG，不得执行工具，不得创造工具名。"
                        "输入引用格式只能是 layer:<id> 或 step:<id>.<output_port>。"
                        + repair_instruction
                    ),
                ),
                LLMMessage(
                    role="user",
                    content=json.dumps(
                        {"goal": goal, "layers": layers, "tool_catalog": catalog},
                        ensure_ascii=False,
                    ),
                ),
            ],
            metadata={
                "planning_source": "llm",
                "allow_mock_fallback": False,
                "planning_request_id": planning_request_id,
            },
        )
        model_harness = StructuredLLMHarness(
            gateway=self.gateway,
            agent_id="gis_workflow_planner",
            operation_id=planning_request_id
            or canonical_digest(
                {
                    "goal": goal,
                    "project_id": project_id,
                    "layers": layers,
                    "repair_feedback": repair_feedback,
                }
            ),
            project_id=project_id,
            llm_role="planner",
            max_llm_calls=1,
            max_duration_seconds=120,
        )
        return await model_harness.structured(request, WorkflowPlanIR)

    def _compile_ir(
        self,
        ir: WorkflowPlanIR,
        goal: str,
        project_id: str,
        selected_layers: list[LayerDescriptor],
        user_id: str,
        permissions: set[str] | None = None,
    ) -> WorkflowDefinition:
        layer_ids = {item.id for item in selected_layers}
        nodes: list[WorkflowNode] = []
        edges: list[WorkflowEdge] = []
        step_ids = {step.id for step in ir.steps}
        if len(step_ids) != len(ir.steps):
            raise ValueError("工作流步骤 ID 不能重复")
        for index, step in enumerate(ir.steps):
            tool = self.service.registry.get(step.tool_name, step.tool_version)
            if not tool.enabled:
                raise ValueError(f"工具已禁用：{step.tool_name}@{step.tool_version}")
            required = set(tool.required_permissions)
            if (
                permissions is not None
                and "*" not in permissions
                and not required.issubset(permissions)
            ):
                raise ValueError(f"没有工具权限：{step.tool_name}")
            inputs: dict[str, NodeInputBinding] = {}
            input_ports = {item.name for item in tool.input_ports}
            for port_name, reference in step.inputs.items():
                if port_name not in input_ports:
                    raise ValueError(f"工具 {step.tool_name} 没有输入端口：{port_name}")
                if reference.startswith("layer:"):
                    layer_id = reference.split(":", 1)[1]
                    if layer_id not in layer_ids:
                        inputs[port_name] = NodeInputBinding(layer_id=layer_id)
                    else:
                        inputs[port_name] = NodeInputBinding(layer_id=layer_id)
                elif reference.startswith("step:"):
                    expression = reference.split(":", 1)[1]
                    upstream_id, _, output_port = expression.partition(".")
                    if upstream_id not in step_ids or not output_port:
                        raise ValueError(f"非法工作流引用：{reference}")
                    inputs[port_name] = NodeInputBinding(
                        source_node_id=upstream_id, source_port=output_port
                    )
                    edges.append(
                        WorkflowEdge(
                            id=f"edge_{upstream_id}_{step.id}_{port_name}",
                            source_node_id=upstream_id,
                            source_port=output_port,
                            target_node_id=step.id,
                            target_port=port_name,
                        )
                    )
                elif reference:
                    if not reference.startswith("literal:"):
                        raise ValueError(f"非法输入引用：{reference}")
                    literal = reference.split(":", 1)[1]
                    try:
                        literal_value = json.loads(literal)
                    except json.JSONDecodeError:
                        literal_value = literal
                    inputs[port_name] = NodeInputBinding(value=literal_value)
            nodes.append(
                WorkflowNode(
                    id=step.id,
                    tool_name=tool.name,
                    tool_version=tool.version,
                    label=step.label or tool.label,
                    inputs=inputs,
                    params=step.params,
                    position=NodePosition(x=80 + (index % 4) * 250, y=100 + (index // 4) * 150),
                    metadata={"planning_source": "llm"},
                )
            )
        output_refs = ir.outputs or [f"step:{ir.steps[-1].id}.output"]
        outputs: list[WorkflowOutput] = []
        for index, reference in enumerate(output_refs, start=1):
            if not reference.startswith("step:"):
                raise ValueError(f"输出必须引用步骤：{reference}")
            node_id, _, port = reference.split(":", 1)[1].partition(".")
            if node_id not in step_ids or not port:
                raise ValueError(f"非法输出引用：{reference}")
            definition = self.service.registry.get(
                next(n.tool_name for n in nodes if n.id == node_id),
                next(n.tool_version for n in nodes if n.id == node_id),
            )
            output = next((item for item in definition.output_ports if item.name == port), None)
            if output is None:
                raise ValueError(f"工具 {definition.name} 没有输出端口：{port}")
            outputs.append(
                WorkflowOutput(
                    name=f"output_{index}",
                    data_type=output.data_type,
                    source_node_id=node_id,
                    source_port=port,
                )
            )
        return WorkflowDefinition(
            workflow_id=f"workflow_{uuid4().hex[:16]}",
            version=1,
            name=f"AI规划：{goal[:80]}",
            description=ir.summary or goal,
            project_id=project_id,
            nodes=nodes,
            edges=edges,
            outputs=outputs,
            created_by=user_id,
            source_type="ai_generated",
            metadata={
                "planning_source": "generated",
                "planning_engine": "llm_tool_catalog",
                "assumptions": ir.assumptions,
                "questions": ir.questions,
            },
        )

    @staticmethod
    def _input_blocking_codes(validation: ValidationResult) -> set[str]:
        """Return errors that a planner must not try to invent away.

        These errors describe project state, access, or user-supplied data.  A
        bounded model repair may fix a malformed DAG, but it must never guess a
        layer, credential, CRS, or required business parameter.
        """

        return {
            "ARTIFACT_NOT_FOUND",
            "CROSS_PROJECT_INPUT",
            "CRS_MISSING",
            "CRS_REPROJECT_REQUIRED",
            "GEOMETRY_UNSUPPORTED",
            "LAYER_NOT_FOUND",
            "MISSING_REQUIRED_INPUT",
            "PARAM_REQUIRED",
            "PATH_NOT_ALLOWED",
            "PERMISSION_DENIED",
            "PROJECT_FORBIDDEN",
            "RASTER_CRS_MISSING",
        }.intersection({issue.code for issue in validation.errors})

    @staticmethod
    def _validation_feedback(validation: ValidationResult) -> str:
        return "; ".join(f"{issue.code}: {issue.message}" for issue in validation.errors[:12])

    async def plan(
        self,
        goal: str,
        *,
        project_id: str,
        selected_layers: list[LayerDescriptor] | None = None,
        user_id: str = "system",
        permissions: set[str] | None = None,
        conversation_id: str | None = None,
        preferred_workflow_id: str | None = None,
        planning_request_id: str | None = None,
    ) -> WorkflowPlanningResult:
        layers = selected_layers or []
        candidates = self._candidate_matches(
            goal,
            project_id,
            layers,
            permissions,
            preferred_workflow_id=preferred_workflow_id,
        )
        public_candidates = [
            WorkflowPlanningCandidate(
                workflow_id=match.workflow.workflow_id,
                version=match.workflow.version,
                name=match.workflow.name,
                score=round(match.score, 4),
                reasons=match.reasons,
                usable=validation.valid and not (match.missing_operations or not match.order_valid),
                validation_errors=[
                    issue.message for issue in validation.issues if issue.severity == "error"
                ],
                covered_operations=match.covered_operations or [],
                missing_operations=match.missing_operations or [],
                coverage_score=round(
                    self._coverage(self._extract_task_spec(goal, layers), match.workflow)[3],
                    4,
                ),
            )
            for match, _, validation in candidates[:5]
        ]
        usable = [
            item
            for item in candidates
            if item[2].valid and not (item[0].missing_operations or not item[0].order_valid)
        ]
        if preferred_workflow_id:
            preferred = next(
                (
                    item
                    for item in candidates
                    if item[0].workflow.workflow_id == preferred_workflow_id
                ),
                None,
            )
            if preferred is not None:
                match, rebound, validation = preferred
                complete = not (match.missing_operations or not match.order_valid)
                copied = self._copy_as_draft(
                    rebound,
                    user_id=user_id,
                    source_id=match.workflow.workflow_id,
                    source_version=match.workflow.version,
                )
                if complete and validation.valid:
                    return WorkflowPlanningResult(
                        status="ready",
                        source="reused",
                        workflow=copied,
                        validation=validation,
                        candidates=public_candidates,
                        selected_workflow_id=match.workflow.workflow_id,
                        selected_workflow_version=match.workflow.version,
                        message="已按你的选择匹配已发布工作流，并创建可编辑规划副本。",
                        planning_engine="published_workflow_search",
                    )
                missing = [
                    *[f"未覆盖操作：{item}" for item in match.missing_operations or []],
                    *[
                        issue.message
                        for issue in validation.issues
                        if issue.code in {"LAYER_NOT_FOUND", "MISSING_INPUT", "PARAM_REQUIRED"}
                    ],
                ]
                return WorkflowPlanningResult(
                    status="needs_input" if complete else "unsupported",
                    source="reused",
                    workflow=copied,
                    validation=validation,
                    candidates=public_candidates,
                    selected_workflow_id=match.workflow.workflow_id,
                    selected_workflow_version=match.workflow.version,
                    missing_inputs=missing,
                    questions=(
                        ["请补充缺少的图层或参数。"]
                        if complete
                        else ["所选工作流未覆盖请求中的全部操作，请调整目标或重新编排。"]
                    ),
                    message=(
                        "已选择该工作流，但仍需要补充输入后才能执行。"
                        if complete
                        else "已选择该工作流，但它未覆盖请求中的全部操作。"
                    ),
                    planning_engine="published_workflow_search",
                )
            return WorkflowPlanningResult(
                status="unsupported",
                candidates=public_candidates,
                message="指定的工作流不是当前项目可访问的已发布版本。",
                planning_engine="published_workflow_search",
            )
        if usable:
            top = usable[0]
            if len(usable) > 1 and abs(top[0].score - usable[1][0].score) < 0.05:
                return WorkflowPlanningResult(
                    status="ambiguous",
                    candidates=public_candidates,
                    questions=["检测到多个适用的已发布工作流，请选择一个继续。"],
                    message="存在多个相近的已发布工作流。",
                )
            match, rebound, validation = top
            copied = self._copy_as_draft(
                rebound,
                user_id=user_id,
                source_id=match.workflow.workflow_id,
                source_version=match.workflow.version,
            )
            return WorkflowPlanningResult(
                status="ready",
                source="reused",
                workflow=copied,
                validation=validation,
                candidates=public_candidates,
                selected_workflow_id=match.workflow.workflow_id,
                selected_workflow_version=match.workflow.version,
                message="已匹配已发布工作流，并创建可编辑规划副本。",
                planning_engine="published_workflow_search",
            )

        # A relevant published template with unresolved inputs is still more
        # useful than silently inventing a different DAG.  Return it as an
        # editable ``needs_input`` draft so the workbench can ask for the
        # missing layer/parameter explicitly.
        if (
            candidates
            and candidates[0][0].score >= 0.25
            and not (candidates[0][0].missing_operations or not candidates[0][0].order_valid)
        ):
            match, rebound, validation = candidates[0]
            copied = self._copy_as_draft(
                rebound,
                user_id=user_id,
                source_id=match.workflow.workflow_id,
                source_version=match.workflow.version,
            )
            return WorkflowPlanningResult(
                status="needs_input",
                source="reused",
                workflow=copied,
                validation=validation,
                candidates=public_candidates,
                selected_workflow_id=match.workflow.workflow_id,
                selected_workflow_version=match.workflow.version,
                missing_inputs=[
                    issue.message
                    for issue in validation.issues
                    if issue.code in {"LAYER_NOT_FOUND", "MISSING_INPUT", "PARAM_REQUIRED"}
                ],
                questions=["请在工作台补充缺少的图层或参数。"],
                message="已匹配相关工作流，但仍需要补充输入后才能执行。",
                planning_engine="published_workflow_search",
            )

        attempts_used = 0
        try:
            real_provider_configured = any(
                getattr(provider, "is_configured", False)
                for name, provider in self.gateway.providers.items()
                if name != "mock"
            )
            if not self.settings.is_production_runtime and not real_provider_configured:
                raise LLMError("development runtime has no configured real planner provider")
            repair_feedback: str | None = None
            last_definition: WorkflowDefinition | None = None
            last_validation: ValidationResult | None = None
            last_ir: WorkflowPlanIR | None = None
            for attempt in range(3):
                attempts_used = attempt
                try:
                    ir = await self._llm_ir(
                        goal,
                        project_id,
                        layers,
                        permissions,
                        conversation_id,
                        planning_request_id=planning_request_id,
                        repair_feedback=repair_feedback,
                    )
                    definition = self._compile_ir(
                        ir,
                        goal,
                        project_id,
                        layers,
                        user_id,
                        permissions=permissions,
                    )
                except (ValueError, KeyError) as exc:
                    if attempt >= 2:
                        raise
                    repair_feedback = f"结构化规划错误：{exc}"
                    continue
                validation = self.service.validator.validate(
                    definition,
                    ValidationContext(
                        project_id=project_id,
                        user_id=user_id,
                        layers={item.id: item for item in layers},
                        permissions=permissions or {"gis.vector.execute", "gis.raster.execute"},
                    ),
                )
                last_definition, last_validation, last_ir = definition, validation, ir
                if validation.valid:
                    return WorkflowPlanningResult(
                        status="ready",
                        source="generated",
                        workflow=definition,
                        validation=validation,
                        candidates=public_candidates,
                        questions=ir.questions,
                        assumptions=ir.assumptions,
                        message="已基于当前可用 GIS 工具生成工作流草稿。",
                        planning_engine="llm_tool_catalog",
                        repair_attempts=attempt,
                    )

                blockers = self._input_blocking_codes(validation)
                if blockers:
                    return WorkflowPlanningResult(
                        status="needs_input",
                        source="generated",
                        workflow=definition,
                        validation=validation,
                        candidates=public_candidates,
                        missing_inputs=[issue.message for issue in validation.errors],
                        questions=ir.questions or ["请补充缺少的图层、参数或坐标参考系。"],
                        assumptions=ir.assumptions,
                        message="工作流结构已生成，但项目输入或参数仍需补充。",
                        planning_engine="llm_tool_catalog",
                        repair_attempts=attempt,
                    )
                if attempt < 2:
                    repair_feedback = self._validation_feedback(validation)

            # Three attempts are an intentional hard limit.  Returning the
            # last draft makes the failure inspectable in the workbench while
            # keeping execution blocked by its invalid validation result.
            return WorkflowPlanningResult(
                status="unsupported",
                source="generated",
                workflow=last_definition,
                validation=last_validation,
                candidates=public_candidates,
                questions=(last_ir.questions if last_ir else []),
                assumptions=(last_ir.assumptions if last_ir else []),
                message="模型规划经过有限修复后仍未通过工作流校验，请在工作台中调整。",
                planning_engine="llm_tool_catalog",
                repair_attempts=2,
            )
        except (LLMError, ValueError, KeyError) as exc:
            # A deliberately injected gateway (tests or an explicitly
            # configured provider) must fail closed after malformed output.
            # The process-global development gateway retains the historical
            # registry fallback when its remote provider is unavailable.
            if self.settings.is_production_runtime or (
                real_provider_configured and self.gateway is not llm_gateway
            ):
                return WorkflowPlanningResult(
                    status="unsupported",
                    candidates=public_candidates,
                    message=f"无法生成受控 GIS 工作流：{exc}",
                    planning_engine="llm_tool_catalog",
                    repair_attempts=attempts_used,
                )
            # Development fallback keeps local workbench demonstrations
            # usable while the real provider is not configured.  It remains
            # registry-grounded and goes through the same validator.
            try:
                # Use an empty search index here.  A published candidate that
                # failed coverage must never be reintroduced by the legacy
                # deterministic generator's own reuse branch.
                fallback_generator = WorkflowGenerator(
                    self.service.registry,
                    self.service.validator,
                    ExistingWorkflowSearch(),
                )
                draft = fallback_generator.generate(
                    goal,
                    project_id=project_id,
                    selected_layers=layers,
                    user_id=user_id,
                )
            except ValueError as fallback_exc:
                return WorkflowPlanningResult(
                    status="needs_input",
                    candidates=public_candidates,
                    missing_inputs=[str(fallback_exc)],
                    message=str(fallback_exc),
                    planning_engine="registry_fallback",
                    repair_attempts=attempts_used,
                )
            return WorkflowPlanningResult(
                status="ready" if draft.validation.valid else "needs_input",
                source="generated",
                workflow=draft.definition,
                validation=draft.validation,
                candidates=public_candidates,
                message="当前未配置真实模型，已使用注册工具目录生成可校验草稿。",
                planning_engine="registry_fallback",
                repair_attempts=max(attempts_used, draft.repair_attempts),
            )
