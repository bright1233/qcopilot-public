from __future__ import annotations

import hashlib
import re
from typing import Any

from app.operator_skills.registry import SkillRegistry, skill_registry
from app.operator_skills.schemas import (
    ParameterCompletion,
    SkillDefinition,
    SkillPlan,
    SkillPlanRequest,
)
from app.workflow.generator import CRSPolicyForGenerator
from app.workflow.schemas import (
    LayerDescriptor,
    NodeInputBinding,
    NodePosition,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowNode,
    WorkflowOutput,
)
from app.workflow.service import WorkflowService


class SkillPlanner:
    def __init__(
        self, workflow_service: WorkflowService, skills: SkillRegistry | None = None
    ) -> None:
        self.workflow_service = workflow_service
        self.skills = skills or skill_registry

    def plan(
        self,
        request: SkillPlanRequest,
        *,
        user_id: str = "system",
        permissions: set[str] | None = None,
    ) -> SkillPlan:
        skill, confidence = self._select_skill(request.goal)
        plan_id = self._plan_id(request)
        if skill is None:
            return SkillPlan(
                plan_id=plan_id,
                goal=request.goal,
                project_id=request.project_id,
                status="needs_input",
                confidence=0,
                requires_confirmation=False,
                messages=["未识别到已发布的任务级 Skill，请补充任务目标或新增 Skill 定义。"],
            )

        foreign_layers = [
            item.id for item in request.selected_layers if item.project_id != request.project_id
        ]
        if foreign_layers:
            return SkillPlan(
                plan_id=plan_id,
                goal=request.goal,
                project_id=request.project_id,
                skill_id=skill.id,
                skill_name=skill.name,
                status="invalid",
                confidence=confidence,
                missing_inputs=[],
                expected_checks=skill.expected_checks,
                messages=[f"图层不属于当前项目：{', '.join(foreign_layers)}"],
            )

        roles = self._resolve_roles(skill, request.selected_layers)
        missing = [role for role in skill.required_layer_roles if role not in roles]
        parameters, completions, parameter_missing = self._resolve_parameters(
            skill, request.goal, request.parameters, roles, request.selected_layers
        )
        missing.extend(parameter_missing)
        if missing:
            return SkillPlan(
                plan_id=plan_id,
                goal=request.goal,
                project_id=request.project_id,
                skill_id=skill.id,
                skill_name=skill.name,
                status="needs_input",
                confidence=confidence,
                parameter_completions=completions,
                resolved_layer_roles={name: item.id for name, item in roles.items()},
                missing_inputs=list(dict.fromkeys(missing)),
                expected_checks=skill.expected_checks,
                messages=["任务已识别，但执行前仍需补充输入。"],
            )

        workflow = self._build_workflow(skill, request, roles, parameters, user_id)
        validation = self.workflow_service.validate(
            workflow,
            layers=request.selected_layers,
            permissions=permissions,
        )
        status = "ready" if validation.valid else "invalid"
        messages = []
        if not validation.valid:
            messages = [item.message for item in validation.errors]
        return SkillPlan(
            plan_id=plan_id,
            goal=request.goal,
            project_id=request.project_id,
            skill_id=skill.id,
            skill_name=skill.name,
            status=status,
            confidence=confidence,
            workflow=workflow,
            validation=validation,
            parameter_completions=completions,
            resolved_layer_roles={name: item.id for name, item in roles.items()},
            missing_inputs=[],
            expected_checks=skill.expected_checks,
            requires_confirmation=True,
            messages=messages,
        )

    def _select_skill(self, goal: str) -> tuple[SkillDefinition | None, float]:
        text = goal.strip().lower()
        special_rules = [
            (
                "geology.prospectivity_screening",
                ("找矿" in text or "成矿预测" in text or ("断层" in text and "异常" in text)),
                0.96,
            ),
            (
                "geology.stratigraphic_unit_modeling",
                any(token in text for token in ("地层建模", "地层单元", "二维地质建模")),
                0.95,
            ),
            (
                "spatial.terrain_slope_analysis",
                any(token in text for token in ("坡度", "terrain slope")),
                0.95,
            ),
            (
                "spatial.vector_clip",
                "裁剪" in text or "clip" in text,
                0.9,
            ),
            (
                "geology.fault_influence_analysis",
                "断层" in text and any(token in text for token in ("缓冲", "影响", "范围")),
                0.94,
            ),
        ]
        for skill_id, matched, confidence in special_rules:
            if matched:
                return self.skills.get(skill_id), confidence

        ranked: list[tuple[float, int, SkillDefinition]] = []
        for skill in self.skills.list():
            hits = sum(term.lower() in text for term in skill.match_terms)
            if hits:
                ranked.append((min(0.55 + hits * 0.12, 0.9), skill.priority, skill))
        if not ranked:
            return None, 0
        confidence, _, skill = max(ranked, key=lambda item: (item[0], item[1]))
        return skill, confidence

    def _resolve_roles(
        self, skill: SkillDefinition, layers: list[LayerDescriptor]
    ) -> dict[str, LayerDescriptor]:
        def text(item: LayerDescriptor) -> str:
            role = item.metadata.get("role", "")
            tags = " ".join(item.metadata.get("tags", []))
            return f"{item.name} {role} {tags}".lower()

        vectors = [item for item in layers if item.layer_type == "vector"]
        polygons = [item for item in vectors if item.geometry_type in {"Polygon", "MultiPolygon"}]
        roles: dict[str, LayerDescriptor] = {}

        def first(items: list[LayerDescriptor], tokens: tuple[str, ...]) -> LayerDescriptor | None:
            return next(
                (item for item in items if any(token in text(item) for token in tokens)), None
            )

        if "fault" in skill.required_layer_roles:
            candidate = first(vectors, ("断层", "fault", "构造线"))
            if candidate:
                roles["fault"] = candidate
        if "anomaly" in skill.required_layer_roles:
            candidate = first(vectors, ("异常", "anomaly", "geochem", "地化", "au"))
            if candidate and candidate.id != roles.get("fault", candidate).id:
                roles["anomaly"] = candidate
        if "stratigraphy" in skill.required_layer_roles:
            candidate = first(polygons, ("地层", "strat", "formation", "层位"))
            if candidate or polygons:
                roles["stratigraphy"] = candidate or polygons[0]
        if "dem" in skill.required_layer_roles:
            rasters = [item for item in layers if item.layer_type == "raster"]
            candidate = first(rasters, ("dem", "高程", "地形"))
            if candidate or rasters:
                roles["dem"] = candidate or rasters[0]
        if "mask" in skill.required_layer_roles:
            candidate = first(polygons, ("边界", "范围", "mask", "研究区"))
            if candidate or polygons:
                roles["mask"] = candidate or polygons[-1]
        if "input" in skill.required_layer_roles:
            mask_id = roles.get("mask").id if roles.get("mask") else None
            candidate = next((item for item in vectors if item.id != mask_id), None)
            if candidate:
                roles["input"] = candidate
        return roles

    def _resolve_parameters(
        self,
        skill: SkillDefinition,
        goal: str,
        supplied: dict[str, Any],
        roles: dict[str, LayerDescriptor],
        layers: list[LayerDescriptor],
    ) -> tuple[dict[str, Any], list[ParameterCompletion], list[str]]:
        values = dict(supplied)
        completions: list[ParameterCompletion] = [
            ParameterCompletion(name=name, value=value, source="user", reason="由调用方显式提供")
            for name, value in supplied.items()
        ]
        missing: list[str] = []

        if skill.id in {
            "geology.prospectivity_screening",
            "geology.fault_influence_analysis",
        }:
            if "distance" not in values:
                match = re.search(r"(\d+(?:\.\d+)?)\s*(km|公里|千米|m|米)?", goal.lower())
                if match:
                    distance = float(match.group(1))
                    unit = match.group(2) or "m"
                    if unit in {"km", "公里", "千米"}:
                        distance *= 1000
                    values["distance"] = distance
                    completions.append(
                        ParameterCompletion(
                            name="distance",
                            value=distance,
                            source="parsed",
                            reason="从自然语言距离表达式解析并统一为米",
                        )
                    )
                else:
                    default = float(skill.optional_parameters["distance"])
                    values["distance"] = default
                    completions.append(
                        ParameterCompletion(
                            name="distance",
                            value=default,
                            source="default",
                            reason="任务未给出距离，使用 Skill 受控默认值",
                        )
                    )
            values.setdefault("distance_unit", "m")
            values.setdefault("segments", 8)
            values.setdefault("dissolve", False)
            values.setdefault("target_crs", "EPSG:3857")

        if skill.id == "geology.prospectivity_screening" and "expression" not in values:
            match = re.search(
                r"\b(au|ag|cu|pb|zn)\s*(>=|<=|>|<|=)\s*(\d+(?:\.\d+)?)",
                goal,
                flags=re.IGNORECASE,
            )
            expression = (
                f"{match.group(1)} {match.group(2)} {match.group(3)}"
                if match
                else str(skill.optional_parameters["expression"])
            )
            values["expression"] = expression
            completions.append(
                ParameterCompletion(
                    name="expression",
                    value=expression,
                    source="parsed" if match else "default",
                    reason="从自然语言阈值解析" if match else "使用 Skill 受控地化异常阈值",
                )
            )

        if skill.id == "spatial.terrain_slope_analysis" and "unit" not in values:
            unit = "percent" if "百分" in goal else "degree"
            values["unit"] = unit
            completions.append(
                ParameterCompletion(
                    name="unit", value=unit, source="parsed", reason="根据坡度表达方式补全"
                )
            )

        if skill.id == "geology.stratigraphic_unit_modeling" and "strata_field" not in values:
            layer = roles.get("stratigraphy")
            candidates = [] if layer is None else list(layer.fields)
            preferred = next(
                (
                    name
                    for name in candidates
                    if name.lower() in {"stratum", "strata", "formation", "horizon", "地层", "层位"}
                    or any(
                        token in name.lower() for token in ("strat", "formation", "地层", "层位")
                    )
                ),
                None,
            )
            if preferred:
                values["strata_field"] = preferred
                completions.append(
                    ParameterCompletion(
                        name="strata_field",
                        value=preferred,
                        source="layer_metadata",
                        reason="从地层图层字段元数据识别",
                    )
                )
            else:
                missing.append("strata_field")
        return values, completions, missing

    def _build_workflow(
        self,
        skill: SkillDefinition,
        request: SkillPlanRequest,
        roles: dict[str, LayerDescriptor],
        parameters: dict[str, Any],
        user_id: str,
    ) -> WorkflowDefinition:
        nodes: list[WorkflowNode] = []
        edges: list[WorkflowEdge] = []

        def node(
            node_id: str,
            tool_name: str,
            label: str,
            *,
            inputs: dict[str, Any] | None = None,
            params: dict[str, Any] | None = None,
            x: float = 0,
            y: float = 0,
        ) -> WorkflowNode:
            return WorkflowNode(
                id=node_id,
                tool_name=tool_name,
                label=label,
                inputs={
                    name: NodeInputBinding.model_validate(value)
                    for name, value in (inputs or {}).items()
                },
                params=params or {},
                position=NodePosition(x=x, y=y),
                metadata={"skill_id": skill.id},
            )

        def connect(
            source: str, target: str, target_port: str, source_port: str = "output"
        ) -> None:
            edges.append(
                WorkflowEdge(
                    id=f"e_{source}_{target}_{target_port}",
                    source_node_id=source,
                    source_port=source_port,
                    target_node_id=target,
                    target_port=target_port,
                )
            )

        if skill.id in {
            "geology.fault_influence_analysis",
            "geology.prospectivity_screening",
        }:
            fault = roles["fault"]
            buffer_input: dict[str, Any] = {"layer_id": fault.id}
            if CRSPolicyForGenerator.requires_reproject(fault, "m"):
                nodes.append(
                    node(
                        "normalize_fault_crs",
                        "vector.reproject",
                        "标准化断层坐标系",
                        inputs={"input": {"layer_id": fault.id}},
                        params={"target_crs": parameters["target_crs"]},
                        x=80,
                        y=100,
                    )
                )
                buffer_input = {
                    "source_node_id": "normalize_fault_crs",
                    "source_port": "output",
                }
            nodes.append(
                node(
                    "fault_buffer",
                    "vector.buffer",
                    "构建断层影响范围",
                    inputs={"input": buffer_input},
                    params={
                        "distance": parameters["distance"],
                        "distance_unit": "m",
                        "segments": parameters["segments"],
                        "dissolve": parameters["dissolve"],
                    },
                    x=340,
                    y=100,
                )
            )
            if any(item.id == "normalize_fault_crs" for item in nodes):
                connect("normalize_fault_crs", "fault_buffer", "input")

            if skill.id == "geology.prospectivity_screening":
                anomaly = roles["anomaly"]
                nodes.extend(
                    [
                        node(
                            "select_anomaly",
                            "vector.select_by_attribute",
                            "提取地化异常",
                            inputs={"input": {"layer_id": anomaly.id}},
                            params={"expression": parameters["expression"]},
                            x=340,
                            y=300,
                        ),
                        node(
                            "prospectivity_intersection",
                            "vector.intersection",
                            "叠加筛选找矿远景区",
                            x=640,
                            y=200,
                        ),
                    ]
                )
                connect("fault_buffer", "prospectivity_intersection", "left")
                connect("select_anomaly", "prospectivity_intersection", "right")

        elif skill.id == "geology.stratigraphic_unit_modeling":
            strata = roles["stratigraphy"]
            nodes.extend(
                [
                    node(
                        "fix_strata_geometry",
                        "vector.fix_geometries",
                        "修复地层面几何",
                        inputs={"input": {"layer_id": strata.id}},
                        x=100,
                        y=120,
                    ),
                    node(
                        "merge_strata",
                        "vector.dissolve",
                        "按地层字段融合",
                        inputs={
                            "input": {
                                "source_node_id": "fix_strata_geometry",
                                "source_port": "output",
                                # Retain the governed source layer for field-schema validation.
                                # Runtime input resolution still prefers source_node_id.
                                "layer_id": strata.id,
                            }
                        },
                        params={"by_field": parameters["strata_field"]},
                        x=380,
                        y=120,
                    ),
                ]
            )
            connect("fix_strata_geometry", "merge_strata", "input")

        elif skill.id == "spatial.terrain_slope_analysis":
            nodes.append(
                node(
                    "terrain_slope",
                    "raster.slope",
                    "计算 DEM 坡度",
                    inputs={"dem": {"layer_id": roles["dem"].id}},
                    params={"unit": parameters["unit"]},
                    x=260,
                    y=120,
                )
            )

        elif skill.id == "spatial.vector_clip":
            nodes.append(
                node(
                    "clip_vector",
                    "vector.clip",
                    "按范围裁剪矢量",
                    inputs={
                        "input": {"layer_id": roles["input"].id},
                        "mask": {"layer_id": roles["mask"].id},
                    },
                    x=260,
                    y=120,
                )
            )
        else:  # pragma: no cover - every published Skill is covered above.
            raise ValueError(f"skill builder is not implemented: {skill.id}")

        output_node = nodes[-1]
        output_port = self.workflow_service.registry.get(output_node.tool_name).output_ports[0]
        return WorkflowDefinition(
            workflow_id=f"skill_wf_{self._digest(request.project_id, skill.id, request.goal)}",
            version=1,
            name=skill.name,
            description=f"任务级 Skill 自动编排：{request.goal}",
            project_id=request.project_id,
            nodes=nodes,
            edges=edges,
            outputs=[
                WorkflowOutput(
                    name="result",
                    data_type=output_port.data_type,
                    source_node_id=output_node.id,
                    source_port=output_port.name,
                )
            ],
            metadata={
                "skill_id": skill.id,
                "skill_version": skill.version,
                "operator_sequence": skill.operator_sequence,
                "goal": request.goal,
            },
            created_by=user_id,
            source_type="ai_generated",
        )

    @classmethod
    def _plan_id(cls, request: SkillPlanRequest) -> str:
        layer_ids = ",".join(sorted(item.id for item in request.selected_layers))
        return f"skill_plan_{cls._digest(request.project_id, request.goal, layer_ids)}"

    @staticmethod
    def _digest(*parts: str) -> str:
        return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:16]
