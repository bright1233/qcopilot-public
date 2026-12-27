from __future__ import annotations

from collections import defaultdict, deque

from pydantic import BaseModel, Field
from pyproj import CRS

from app.workflow.contracts import validate_parameters
from app.workflow.data_nodes import data_layer_id, resolve_definition
from app.workflow.graph import is_disabled, materialize_executable_workflow
from app.workflow.registry import GISToolRegistry, UnknownGISToolError, port_compatible
from app.workflow.schemas import (
    GISToolDefinition,
    LayerDescriptor,
    NodeInputBinding,
    ValidationIssue,
    ValidationResult,
    WorkflowDefinition,
    WorkflowNode,
)
from app.workflow.subworkflow import SubworkflowResolutionError, expand_workflow


class ValidationContext(BaseModel):
    project_id: str
    user_id: str = "system"
    permissions: set[str] = Field(
        default_factory=lambda: {"gis.vector.execute", "gis.raster.execute"}
    )
    layers: dict[str, LayerDescriptor] = Field(default_factory=dict)
    artifacts: dict[str, LayerDescriptor] = Field(default_factory=dict)
    confirmation_passed: bool = False
    invalid_geometry_strategy: str = "fail"
    # Authoring/publish validation may verify the graph before concrete
    # project layers are selected.  Execution always leaves this false.
    allow_unbound_layers: bool = False


class CRSPolicyService:
    @staticmethod
    def parse(value: str | None) -> CRS | None:
        if not value:
            return None
        try:
            return CRS.from_user_input(value)
        except (TypeError, ValueError):
            return None

    @classmethod
    def is_geographic(cls, value: str | None) -> bool:
        crs = cls.parse(value)
        return bool(crs and crs.is_geographic)

    @classmethod
    def is_projected(cls, value: str | None) -> bool:
        crs = cls.parse(value)
        return bool(crs and crs.is_projected)

    @classmethod
    def distance_requires_projected(cls, value: str | None, unit: str) -> bool:
        metric_units = {"m", "km", "meter", "metre", "kilometer", "kilometre"}
        return unit in metric_units and not cls.is_projected(value)

    @classmethod
    def compatible(cls, left: str | None, right: str | None) -> bool:
        if not left or not right:
            return False
        a, b = cls.parse(left), cls.parse(right)
        return bool(a and b and a == b)


class ParameterValidator:
    def validate(self, node: WorkflowNode, definition: GISToolDefinition) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        schema = definition.parameter_schema
        keyword_codes = {
            "required": "PARAM_REQUIRED",
            "type": "PARAM_TYPE",
            "enum": "PARAM_ENUM",
            "const": "PARAM_ENUM",
            "additionalProperties": "PARAM_UNKNOWN",
            "minimum": "PARAM_RANGE",
            "maximum": "PARAM_RANGE",
            "exclusiveMinimum": "PARAM_RANGE",
            "exclusiveMaximum": "PARAM_RANGE",
            "minItems": "PARAM_RANGE",
            "maxItems": "PARAM_RANGE",
            "minLength": "PARAM_RANGE",
            "maxLength": "PARAM_TOO_LARGE",
            "minProperties": "PARAM_RANGE",
            "maxProperties": "PARAM_TOO_LARGE",
        }
        for error in validate_parameters(schema, node.params):
            path = error.get("path") or []
            parameter = str(path[0]) if path else None
            keyword = str(error.get("keyword") or "schema")
            code = keyword_codes.get(keyword, "PARAM_SCHEMA")
            issues.append(
                ValidationIssue(
                    code=code,
                    message=(
                        f"参数 {parameter} 校验失败：{error['message']}"
                        if parameter
                        else f"参数 Schema 校验失败：{error['message']}"
                    ),
                    node_id=node.id,
                    details={
                        "tool": definition.name,
                        "parameter": parameter,
                        "path": path,
                        "keyword": keyword,
                    },
                )
            )
        distance = node.params.get("distance")
        if isinstance(distance, (int, float)) and distance > 10_000_000:
            issues.append(
                ValidationIssue(
                    code="PARAM_TOO_LARGE",
                    message="距离参数超过安全上限",
                    node_id=node.id,
                    details={"parameter": "distance", "maximum": 10_000_000},
                )
            )
        if definition.name == "vector.buffer":
            segments = node.params.get("segments", 8)
            if not isinstance(segments, int) or not 1 <= segments <= 64:
                issues.append(
                    ValidationIssue(
                        code="PARAM_RANGE", message="segments 必须在 1 到 64 之间", node_id=node.id
                    )
                )
        if definition.name == "raster.hillshade":
            azimuth = node.params.get("azimuth", 315)
            altitude = node.params.get("altitude", 45)
            z_factor = node.params.get("z_factor", 1)
            if isinstance(azimuth, (int, float)) and not 0 <= azimuth <= 360:
                issues.append(
                    ValidationIssue(
                        code="PARAM_RANGE", message="azimuth 必须在 0 到 360 之间", node_id=node.id
                    )
                )
            if isinstance(altitude, (int, float)) and not 0 < altitude <= 90:
                issues.append(
                    ValidationIssue(
                        code="PARAM_RANGE",
                        message="altitude 必须大于 0 且不超过 90",
                        node_id=node.id,
                    )
                )
            if isinstance(z_factor, (int, float)) and z_factor <= 0:
                issues.append(
                    ValidationIssue(
                        code="PARAM_RANGE", message="z_factor 必须大于 0", node_id=node.id
                    )
                )
        if definition.name == "raster.weighted_overlay":
            weights = node.params.get("weights")
            if isinstance(weights, list) and weights and not abs(sum(weights) - 1.0) <= 1e-6:
                issues.append(
                    ValidationIssue(
                        code="PARAM_RANGE", message="weights 总和必须为 1", node_id=node.id
                    )
                )
        return issues


class GeometryValidator:
    def validate(
        self,
        node: WorkflowNode,
        definition: GISToolDefinition,
        layers: dict[str, LayerDescriptor],
    ) -> list[ValidationIssue]:
        vector_ports = {
            port.name: port
            for port in definition.input_ports
            if port.data_type in {"VectorLayer", "Point", "LineString", "Polygon", "AnyVector"}
        }
        if not vector_ports:
            return []
        issues: list[ValidationIssue] = []
        for port_name, binding in node.inputs.items():
            if port_name not in vector_ports:
                continue
            binding = NodeInputBinding.model_validate(binding)
            descriptor = layers.get(binding.layer_id or "") or layers.get(binding.artifact_id or "")
            if not descriptor or not descriptor.geometry_type:
                continue
            geometry = descriptor.geometry_type
            supported = definition.supported_geometry_types
            if supported and not any(
                item == geometry or (item == "Multi*" and geometry.startswith("Multi"))
                for item in supported
            ):
                issues.append(
                    ValidationIssue(
                        code="GEOMETRY_UNSUPPORTED",
                        message=f"端口 {port_name} 不支持几何类型 {geometry}",
                        node_id=node.id,
                        port=port_name,
                    )
                )
            if descriptor.metadata.get("invalid_geometry"):
                issues.append(
                    ValidationIssue(
                        code="GEOMETRY_INVALID",
                        message="输入图层存在无效几何，需显式使用 vector.fix_geometries",
                        node_id=node.id,
                        port=port_name,
                    )
                )
        return issues


class RasterValidator:
    def validate(
        self, node: WorkflowNode, layers: dict[str, LayerDescriptor]
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for port_name, binding in node.inputs.items():
            binding = NodeInputBinding.model_validate(binding)
            descriptor = layers.get(binding.layer_id or "") or layers.get(binding.artifact_id or "")
            if not descriptor or descriptor.layer_type != "raster":
                continue
            if descriptor.raster is None:
                issues.append(
                    ValidationIssue(
                        code="RASTER_METADATA_MISSING",
                        message="栅格缺少统一 RasterMetadata",
                        node_id=node.id,
                        port=port_name,
                    )
                )
            elif not descriptor.raster.crs:
                issues.append(
                    ValidationIssue(
                        code="RASTER_CRS_MISSING",
                        message="栅格缺少 CRS",
                        node_id=node.id,
                        port=port_name,
                    )
                )
        return issues

    def validate_alignment(
        self, left: LayerDescriptor, right: LayerDescriptor
    ) -> list[ValidationIssue]:
        if not left.raster or not right.raster:
            return []
        issues: list[ValidationIssue] = []
        if not CRSPolicyService.compatible(left.raster.crs, right.raster.crs):
            issues.append(
                ValidationIssue(
                    code="RASTER_CRS_MISMATCH",
                    message="多栅格运算必须显式 reproject",
                )
            )
        if (left.raster.resolution_x, left.raster.resolution_y) != (
            right.raster.resolution_x,
            right.raster.resolution_y,
        ):
            issues.append(
                ValidationIssue(
                    code="RASTER_RESOLUTION_MISMATCH",
                    message="多栅格运算必须显式 resample",
                )
            )
        if left.raster.width != right.raster.width or left.raster.height != right.raster.height:
            issues.append(
                ValidationIssue(code="RASTER_GRID_MISMATCH", message="多栅格运算网格未对齐")
            )
        if left.raster.transform and right.raster.transform:
            if len(left.raster.transform) != len(right.raster.transform) or any(
                abs(float(a) - float(b)) > 1e-9
                for a, b in zip(left.raster.transform, right.raster.transform, strict=False)
            ):
                issues.append(
                    ValidationIssue(
                        code="RASTER_AFFINE_MISMATCH", message="多栅格运算仿射网格未对齐"
                    )
                )
        return issues

    def validate_weighted_overlay(
        self, node: WorkflowNode, layers: dict[str, LayerDescriptor]
    ) -> list[ValidationIssue]:
        if node.tool_name != "raster.weighted_overlay":
            return []
        issues: list[ValidationIssue] = []
        bindings = []
        bound_names: list[str] = []
        for name in ("raster_1", "raster_2", "raster_3", "raster_4"):
            raw = node.inputs.get(name)
            if raw is None:
                continue
            bound_names.append(name)
            binding = NodeInputBinding.model_validate(raw)
            descriptor = layers.get(binding.layer_id or "") or layers.get(binding.artifact_id or "")
            if descriptor is not None:
                bindings.append((name, descriptor))
        for index, (name, descriptor) in enumerate(bindings):
            if descriptor.layer_type != "raster":
                issues.append(
                    ValidationIssue(
                        code="RASTER_INPUT_REQUIRED",
                        message=f"{name} 必须是栅格图层",
                        node_id=node.id,
                        port=name,
                    )
                )
            if index:
                for issue in self.validate_alignment(bindings[0][1], descriptor):
                    issue.node_id = node.id
                    issue.port = name
                    issues.append(issue)
        weights = node.params.get("weights")
        if isinstance(weights, list) and bound_names and len(weights) != len(bound_names):
            issues.append(
                ValidationIssue(
                    code="WEIGHT_COUNT_MISMATCH",
                    message="weights 数量必须与已绑定的栅格数量一致",
                    node_id=node.id,
                )
            )
        return issues

    def validate_contract(
        self, node: WorkflowNode, layers: dict[str, LayerDescriptor]
    ) -> list[ValidationIssue]:
        """Validate deterministic raster contracts before a worker is queued."""
        issues: list[ValidationIssue] = []
        raster_inputs: list[tuple[str, LayerDescriptor]] = []
        for port_name, binding in node.inputs.items():
            parsed = NodeInputBinding.model_validate(binding)
            descriptor = layers.get(parsed.layer_id or "") or layers.get(parsed.artifact_id or "")
            if descriptor and descriptor.layer_type == "raster":
                raster_inputs.append((port_name, descriptor))
        single_band_tools = {
            "raster.hillshade",
            "raster.zonal_statistics",
            "raster.proximity",
            "raster.idw_interpolation",
            "raster.nearest_interpolation",
            "raster.tin_interpolation",
            "raster.rbf_interpolation",
            "raster.fill_sinks",
            "raster.flow_direction_d8",
            "raster.flow_accumulation",
            "raster.polygonize",
        }
        if node.tool_name in single_band_tools:
            for port_name, descriptor in raster_inputs:
                if descriptor.raster and descriptor.raster.band_count != 1:
                    issues.append(
                        ValidationIssue(
                            code="RASTER_SINGLE_BAND_REQUIRED",
                            message=f"{port_name} 必须是单波段栅格",
                            node_id=node.id,
                            port=port_name,
                        )
                    )
        projected_tools = {
            "raster.hillshade",
            "raster.proximity",
            "raster.idw_interpolation",
            "raster.nearest_interpolation",
            "raster.tin_interpolation",
            "raster.rbf_interpolation",
            "raster.flow_direction_d8",
        }
        if node.tool_name in projected_tools:
            for port_name, descriptor in raster_inputs:
                if descriptor.crs and not CRSPolicyService.is_projected(descriptor.crs):
                    issues.append(
                        ValidationIssue(
                            code="RASTER_PROJECTED_CRS_REQUIRED",
                            message=f"{port_name} 必须使用带线性单位的投影 CRS",
                            node_id=node.id,
                            port=port_name,
                        )
                    )
        if node.tool_name in {
            "raster.rasterize_vector",
            "raster.idw_interpolation",
            "raster.nearest_interpolation",
            "raster.tin_interpolation",
            "raster.rbf_interpolation",
        }:
            raster = next(
                (descriptor for name, descriptor in raster_inputs if name == "template"), None
            )
            vector_binding = node.inputs.get("vector") or node.inputs.get("points")
            vector = None
            if vector_binding is not None:
                parsed = NodeInputBinding.model_validate(vector_binding)
                vector = layers.get(parsed.layer_id or "") or layers.get(parsed.artifact_id or "")
            if raster and vector:
                if (
                    not raster.crs
                    or not vector.crs
                    or not CRSPolicyService.compatible(raster.crs, vector.crs)
                ):
                    issues.append(
                        ValidationIssue(
                            code="RASTER_VECTOR_CRS_MISMATCH",
                            message="矢量和模板栅格必须使用等价 CRS",
                            node_id=node.id,
                        )
                    )
        return issues


class FieldValidator:
    FIELD_TOOLS = {
        "vector.select_by_attribute",
        "vector.dissolve",
        "vector.statistics",
        "vector.calculate_field",
    }

    def validate(
        self, node: WorkflowNode, layers: dict[str, LayerDescriptor]
    ) -> list[ValidationIssue]:
        if node.tool_name not in self.FIELD_TOOLS:
            return []
        field = node.params.get("by_field") or node.params.get("field")
        expression = node.params.get("expression", "")
        descriptor = next(
            (
                layers.get(NodeInputBinding.model_validate(binding).layer_id or "")
                for binding in node.inputs.values()
                if NodeInputBinding.model_validate(binding).layer_id
            ),
            None,
        )
        fields = descriptor.fields if descriptor else {}
        issues: list[ValidationIssue] = []
        if node.tool_name == "vector.select_by_attribute" and not expression:
            issues.append(
                ValidationIssue(
                    code="FIELD_EXPRESSION_REQUIRED", message="属性筛选需要表达式", node_id=node.id
                )
            )
        if field:
            exact = [name for name in fields if name.lower() == str(field).lower()]
            fuzzy = [name for name in fields if str(field).lower() in name.lower()]
            if not exact and not fuzzy:
                issues.append(
                    ValidationIssue(
                        code="FIELD_NOT_FOUND", message=f"字段不存在：{field}", node_id=node.id
                    )
                )
            elif len(fuzzy) > 1 and not exact:
                issues.append(
                    ValidationIssue(
                        code="FIELD_AMBIGUOUS",
                        message=f"字段存在歧义，请选择：{', '.join(fuzzy)}",
                        node_id=node.id,
                        details={"candidates": fuzzy},
                    )
                )
        if expression and ("eval(" in expression or "__" in expression or ";" in expression):
            issues.append(
                ValidationIssue(
                    code="UNSAFE_EXPRESSION",
                    message="表达式包含不允许的执行语法",
                    node_id=node.id,
                )
            )
        return issues


class PermissionRiskValidator:
    def validate(
        self,
        workflow: WorkflowDefinition,
        registry: GISToolRegistry,
        context: ValidationContext,
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        if workflow.project_id != context.project_id:
            issues.append(
                ValidationIssue(
                    code="PROJECT_FORBIDDEN", message="Workflow project 与执行 project 不一致"
                )
            )
        for node in workflow.nodes:
            try:
                tool = registry.get(node.tool_name, node.tool_version)
            except UnknownGISToolError:
                continue
            missing = [
                permission
                for permission in tool.required_permissions
                if "*" not in context.permissions and permission not in context.permissions
            ]
            if missing:
                issues.append(
                    ValidationIssue(
                        code="PERMISSION_DENIED",
                        message=f"缺少工具权限：{', '.join(missing)}",
                        node_id=node.id,
                    )
                )
            for binding in node.inputs.values():
                binding = NodeInputBinding.model_validate(binding)
                if binding.layer_id:
                    if (
                        ":\\" in binding.layer_id
                        or "/" in binding.layer_id
                        or ".." in binding.layer_id
                    ):
                        issues.append(
                            ValidationIssue(
                                code="PATH_NOT_ALLOWED",
                                message="Workflow 不允许传入系统路径",
                                node_id=node.id,
                            )
                        )
                    elif (
                        binding.layer_id not in context.layers
                        and not context.allow_unbound_layers
                    ):
                        issues.append(
                            ValidationIssue(
                                code="LAYER_NOT_FOUND",
                                message=f"输入图层不存在：{binding.layer_id}",
                                node_id=node.id,
                            )
                        )
                if binding.artifact_id and binding.artifact_id not in context.artifacts:
                    issues.append(
                        ValidationIssue(
                            code="ARTIFACT_NOT_FOUND",
                            message=f"输入 Artifact 不存在：{binding.artifact_id}",
                            node_id=node.id,
                        )
                    )
                descriptor = context.layers.get(binding.layer_id or "") or context.artifacts.get(
                    binding.artifact_id or ""
                )
                if descriptor and descriptor.project_id != context.project_id:
                    issues.append(
                        ValidationIssue(
                            code="CROSS_PROJECT_INPUT",
                            message="输入图层不属于当前项目",
                            node_id=node.id,
                        )
                    )
            if tool.risk_level in {"high", "critical"} and not context.confirmation_passed:
                issues.append(
                    ValidationIssue(
                        code="CONFIRMATION_REQUIRED",
                        message="高风险 Workflow 尚未确认",
                        node_id=node.id,
                        severity="warning",
                    )
                )
        return issues


class DAGValidator:
    def validate(
        self, workflow: WorkflowDefinition, registry: GISToolRegistry
    ) -> tuple[list[ValidationIssue], list[str]]:
        issues: list[ValidationIssue] = []
        nodes = {node.id: node for node in workflow.nodes}
        if len(nodes) != len(workflow.nodes):
            issues.append(ValidationIssue(code="DUPLICATE_NODE_ID", message="Node ID 必须唯一"))
        edge_ids = [edge.id for edge in workflow.edges]
        if len(set(edge_ids)) != len(edge_ids):
            issues.append(ValidationIssue(code="DUPLICATE_EDGE_ID", message="Edge ID 必须唯一"))
        adjacency: dict[str, set[str]] = defaultdict(set)
        indegree = {node_id: 0 for node_id in nodes}
        for edge in workflow.edges:
            if edge.source_node_id not in nodes or edge.target_node_id not in nodes:
                issues.append(
                    ValidationIssue(
                        code="EDGE_NODE_NOT_FOUND",
                        message="Edge 引用了不存在的 Node",
                        details={"edge_id": edge.id},
                    )
                )
                continue
            try:
                source = resolve_definition(nodes[edge.source_node_id], registry)
                target = resolve_definition(nodes[edge.target_node_id], registry)
                source_port = next(
                    port for port in source.output_ports if port.name == edge.source_port
                )
                target_port = next(
                    port for port in target.input_ports if port.name == edge.target_port
                )
                if not port_compatible(source_port.data_type, target_port.data_type):
                    issues.append(
                        ValidationIssue(
                            code="PORT_TYPE_MISMATCH",
                            message="Edge 的 source/target Port 类型不兼容",
                            details={"edge_id": edge.id},
                        )
                    )
            except (UnknownGISToolError, StopIteration):
                issues.append(
                    ValidationIssue(
                        code="PORT_NOT_FOUND",
                        message="Edge 引用了不存在的 Port",
                        details={"edge_id": edge.id},
                    )
                )
            if edge.target_node_id not in adjacency[edge.source_node_id]:
                adjacency[edge.source_node_id].add(edge.target_node_id)
                indegree[edge.target_node_id] += 1
        for node in workflow.nodes:
            try:
                definition = resolve_definition(node, registry)
            except UnknownGISToolError:
                continue
            for port in definition.input_ports:
                binding = node.inputs.get(port.name)
                if binding is not None:
                    binding = NodeInputBinding.model_validate(binding)
                connected = any(
                    edge.target_node_id == node.id and edge.target_port == port.name
                    for edge in workflow.edges
                )
                if (
                    port.required
                    and not connected
                    and (binding is None or (not binding.is_reference and binding.value is None))
                ):
                    issues.append(
                        ValidationIssue(
                            code="MISSING_REQUIRED_INPUT",
                            message=f"缺少必需输入：{port.name}",
                            node_id=node.id,
                            port=port.name,
                        )
                    )
        queue = deque(node_id for node_id, count in indegree.items() if count == 0)
        ordered: list[str] = []
        while queue:
            current = queue.popleft()
            ordered.append(current)
            for child in adjacency[current]:
                indegree[child] -= 1
                if indegree[child] == 0:
                    queue.append(child)
        if len(ordered) != len(nodes):
            issues.append(ValidationIssue(code="DAG_CYCLE", message="Workflow DAG 不能包含循环"))
        if workflow.outputs:
            output_names: set[str] = set()
            for output in workflow.outputs:
                if output.source_node_id not in nodes:
                    issues.append(
                        ValidationIssue(
                            code="OUTPUT_NODE_NOT_FOUND", message="输出引用不存在的 Node"
                        )
                    )
                    continue
                if output.name in output_names:
                    issues.append(
                        ValidationIssue(
                            code="DUPLICATE_OUTPUT_NAME",
                            message="Workflow 输出名称必须唯一",
                            details={"name": output.name},
                        )
                    )
                output_names.add(output.name)
                try:
                    definition = resolve_definition(nodes[output.source_node_id], registry)
                    next(
                        port for port in definition.output_ports if port.name == output.source_port
                    )
                except (UnknownGISToolError, StopIteration):
                    issues.append(
                        ValidationIssue(
                            code="OUTPUT_PORT_NOT_FOUND",
                            message="Workflow 输出引用不存在的 Port",
                            node_id=output.source_node_id,
                            port=output.source_port,
                            details={"name": output.name},
                        )
                    )
        return issues, ordered


class WorkflowValidator:
    def __init__(self, registry: GISToolRegistry, workflow_loader=None) -> None:
        self.registry = registry
        self.workflow_loader = workflow_loader
        self.dag = DAGValidator()
        self.parameters = ParameterValidator()
        self.crs = CRSPolicyService()
        self.geometry = GeometryValidator()
        self.raster = RasterValidator()
        self.fields = FieldValidator()
        self.permissions = PermissionRiskValidator()

    def expand(self, workflow: WorkflowDefinition) -> WorkflowDefinition:
        """Flatten saved workflow nodes when a composition loader is configured."""

        if not any(node.node_type == "subworkflow" for node in workflow.nodes):
            return workflow
        if self.workflow_loader is None:
            raise SubworkflowResolutionError(
                "SUBWORKFLOW_LOADER_UNAVAILABLE", "当前运行时未配置子工作流加载器"
            )
        return expand_workflow(workflow, self.workflow_loader)

    def validate(
        self, workflow: WorkflowDefinition, context: ValidationContext
    ) -> ValidationResult:
        if workflow.nodes and all(is_disabled(node.metadata) for node in workflow.nodes):
            return ValidationResult(
                valid=False,
                issues=[
                    ValidationIssue(
                        code="NO_ENABLED_NODE", message="Workflow 至少需要一个已启用节点"
                    )
                ],
                ordered_node_ids=[],
                requires_confirmation=False,
            )
        issues: list[ValidationIssue] = []
        try:
            workflow = self.expand(workflow)
        except SubworkflowResolutionError as exc:
            return ValidationResult(
                valid=False,
                issues=[
                    ValidationIssue(
                        code=exc.code,
                        message=str(exc),
                        node_id=None,
                        details={"workflow_id": exc.workflow_id} if exc.workflow_id else {},
                    )
                ],
                ordered_node_ids=[],
                requires_confirmation=False,
            )
        workflow = materialize_executable_workflow(workflow)
        descriptors = {**context.layers, **context.artifacts}
        for node in workflow.nodes:
            if node.node_type == "data":
                layer_id = data_layer_id(node)
                if not layer_id:
                    issues.append(
                        ValidationIssue(
                            code="DATA_REF_REQUIRED",
                            message="数据节点必须绑定项目图层",
                            node_id=node.id,
                        )
                    )
                    continue
                if ":\\" in layer_id or "/" in layer_id or ".." in layer_id:
                    issues.append(
                        ValidationIssue(
                            code="PATH_NOT_ALLOWED",
                            message="数据节点不允许传入系统路径",
                            node_id=node.id,
                        )
                    )
                descriptor = descriptors.get(layer_id)
                if descriptor is None and not context.allow_unbound_layers:
                    issues.append(
                        ValidationIssue(
                            code="LAYER_NOT_FOUND",
                            message=f"输入图层不存在：{layer_id}",
                            node_id=node.id,
                        )
                    )
                elif descriptor and descriptor.project_id != context.project_id:
                    issues.append(
                        ValidationIssue(
                            code="CROSS_PROJECT_INPUT",
                            message="数据节点不属于当前项目",
                            node_id=node.id,
                        )
                    )
                continue
            try:
                definition = self.registry.get(node.tool_name, node.tool_version)
            except UnknownGISToolError:
                issues.append(
                    ValidationIssue(
                        code="TOOL_NOT_REGISTERED",
                        message=f"工具未注册：{node.tool_name}",
                        node_id=node.id,
                    )
                )
                continue
            if not definition.enabled:
                issues.append(
                    ValidationIssue(
                        code="TOOL_DISABLED",
                        message=f"工具已禁用：{node.tool_name}",
                        node_id=node.id,
                    )
                )
            issues.extend(self.parameters.validate(node, definition))
            issues.extend(self.geometry.validate(node, definition, descriptors))
            issues.extend(self.raster.validate(node, descriptors))
            issues.extend(self.raster.validate_contract(node, descriptors))
            issues.extend(self.raster.validate_weighted_overlay(node, descriptors))
            issues.extend(self.fields.validate(node, descriptors))
            if node.tool_name == "vector.buffer":
                binding = node.inputs.get("input")
                if binding is not None:
                    binding = NodeInputBinding.model_validate(binding)
                descriptor = descriptors.get(binding.layer_id or "") if binding else None
                unit = str(node.params.get("distance_unit", "m"))
                if descriptor and self.crs.distance_requires_projected(descriptor.crs, unit):
                    issues.append(
                        ValidationIssue(
                            code="CRS_REPROJECT_REQUIRED",
                            message=(
                                "距离缓冲必须在适合的投影 CRS 中执行，请显式加入 vector.reproject"
                            ),
                            node_id=node.id,
                        )
                    )
            for binding in node.inputs.values():
                binding = NodeInputBinding.model_validate(binding)
                descriptor = descriptors.get(binding.layer_id or "") or descriptors.get(
                    binding.artifact_id or ""
                )
                if descriptor and descriptor.layer_type == "vector" and not descriptor.crs:
                    issues.append(
                        ValidationIssue(
                            code="CRS_MISSING", message="矢量输入缺少 CRS", node_id=node.id
                        )
                    )
        dag_issues, ordered = self.dag.validate(workflow, self.registry)
        issues.extend(dag_issues)
        issues.extend(self.permissions.validate(workflow, self.registry, context))
        error_count = sum(issue.severity == "error" for issue in issues)
        requires_confirmation = (
            any(issue.code == "CONFIRMATION_REQUIRED" for issue in issues)
            or workflow.source_type in {"ai_generated", "template"}
            or bool(workflow.metadata.get("requires_confirmation"))
        )
        return ValidationResult(
            valid=error_count == 0,
            issues=issues,
            ordered_node_ids=ordered,
            requires_confirmation=requires_confirmation,
        )
