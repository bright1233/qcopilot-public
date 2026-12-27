from __future__ import annotations

from typing import Any

from app.operator_skills.planner import SkillPlanner
from app.operator_skills.registry import OperatorRegistry, operator_registry, skill_registry
from app.operator_skills.schemas import (
    EvaluationCase,
    EvaluationCaseResult,
    EvaluationReport,
    InspectionCheck,
    OperatorExecutionRequest,
    SkillExecutionRequest,
    SkillExecutionResult,
    SkillPlan,
    SkillPlanRequest,
)
from app.workflow.registry import port_compatible
from app.workflow.schemas import (
    LayerDescriptor,
    NodeInputBinding,
    WorkflowDefinition,
    WorkflowNode,
    WorkflowOutput,
)
from app.workflow.service import WorkflowService, workflow_service


class OperatorSkillService:
    def __init__(
        self,
        workflows: WorkflowService | None = None,
        operators: OperatorRegistry | None = None,
    ) -> None:
        self.workflows = workflows or workflow_service
        self.operators = operators or operator_registry
        self.skills = skill_registry
        for definition in self.operators.list():
            self.workflows.registry.get(definition.workflow_tool_name)
        self.planner = SkillPlanner(self.workflows, self.skills)

    def plan(
        self,
        request: SkillPlanRequest,
        *,
        user_id: str = "system",
        permissions: set[str] | None = None,
    ) -> SkillPlan:
        return self.planner.plan(request, user_id=user_id, permissions=permissions)

    async def execute(
        self,
        request: SkillExecutionRequest,
        *,
        permissions: set[str] | None = None,
    ) -> SkillExecutionResult:
        plan = request.plan
        if plan.status != "ready" or plan.workflow is None or plan.skill_id is None:
            raise ValueError("only a ready Skill plan can be executed")
        if plan.workflow.source_type != "ai_generated":
            raise ValueError("Skill execution requires an AI-generated workflow plan")
        if plan.workflow.project_id != plan.project_id:
            raise ValueError("Skill plan project scope is inconsistent")
        if plan.workflow.metadata.get("skill_id") != plan.skill_id:
            raise ValueError("Skill plan provenance is inconsistent")
        run = await self.workflows.execute(
            plan.workflow,
            project_id=plan.project_id,
            layers=request.selected_layers,
            permissions=permissions,
            confirmed=request.confirmed,
            task_id=request.task_id,
        )
        return SkillExecutionResult(
            plan_id=plan.plan_id,
            skill_id=plan.skill_id,
            run_id=run.id,
            status=run.status,
            checks=self._inspect(run, plan),
            artifacts=run.artifacts,
            layers=run.layers,
            error=run.error,
        )

    def build_operator_workflow(
        self, operator_id: str, request: OperatorExecutionRequest, *, user_id: str = "system"
    ) -> WorkflowDefinition:
        definition = self.operators.get(operator_id)
        self._validate_operator_request(definition, request)
        parameters = self.operators.validate_input(operator_id, request.parameters)
        known_layers = {item.id: item for item in request.selected_layers}
        inputs: dict[str, NodeInputBinding] = {}
        for field_name, port_name in definition.input_bindings.items():
            layer_id = str(parameters[field_name])
            if layer_id not in known_layers:
                raise ValueError(f"operator input layer is missing: {layer_id}")
            inputs[port_name] = NodeInputBinding(layer_id=layer_id)
        node_params = {
            name: parameters[name] for name in definition.parameter_names if name in parameters
        }
        tool = self.workflows.registry.get(definition.workflow_tool_name)
        node = WorkflowNode(
            id="operator",
            tool_name=definition.workflow_tool_name,
            label=definition.display_name,
            inputs=inputs,
            params=node_params,
            metadata={"operator_id": definition.id, "operator_version": definition.version},
        )
        output = tool.output_ports[0]
        return WorkflowDefinition(
            workflow_id=f"operator_wf_{operator_id.replace('.', '_')}",
            version=1,
            name=definition.display_name,
            description=definition.description,
            project_id=request.project_id,
            nodes=[node],
            outputs=[
                WorkflowOutput(
                    name="result",
                    data_type=output.data_type,
                    source_node_id=node.id,
                    source_port=output.name,
                )
            ],
            metadata={"operator_id": definition.id, "mcp_name": definition.mcp_name},
            created_by=user_id,
            source_type="ai_generated",
        )

    def _validate_operator_request(
        self, definition: Any, request: OperatorExecutionRequest
    ) -> None:
        constraints = definition.constraints
        if request.mode not in constraints.allowed_modes:
            raise ValueError(f"operator is not allowed in mode: {request.mode}")
        if len(request.selected_layers) > constraints.max_input_layers:
            raise ValueError(
                f"operator accepts at most {constraints.max_input_layers} input layers"
            )
        if any(item.project_id != request.project_id for item in request.selected_layers):
            raise ValueError("operator input layer belongs to another project")

        for field_name, port_name in definition.input_bindings.items():
            layer_id = request.parameters.get(field_name)
            descriptor = next(
                (item for item in request.selected_layers if item.id == layer_id), None
            )
            if descriptor is None:
                continue
            ports = self.workflows.registry.get(definition.workflow_tool_name).input_ports
            port = next((item for item in ports if item.name == port_name), None)
            if port is None:
                raise ValueError(f"operator binding points to unknown port: {port_name}")
            actual = self._descriptor_type(descriptor)
            if not port_compatible(actual, port.data_type):
                raise ValueError(
                    f"layer {descriptor.id} type {actual} is incompatible with port {port_name}"
                )
            supported_geometry = constraints.supported_geometry_types
            if (
                supported_geometry
                and descriptor.geometry_type
                and not any(
                    item == descriptor.geometry_type
                    or (item == "Multi*" and descriptor.geometry_type.startswith("Multi"))
                    for item in supported_geometry
                )
            ):
                raise ValueError(
                    f"layer {descriptor.id} geometry is not supported by operator {definition.id}"
                )
            if constraints.supported_crs_modes:
                crs_mode = self._crs_mode(descriptor.crs)
                if crs_mode is None or crs_mode not in constraints.supported_crs_modes:
                    raise ValueError(
                        f"layer {descriptor.id} CRS mode {crs_mode or 'unknown'} is not supported"
                    )

    @staticmethod
    def _descriptor_type(descriptor: LayerDescriptor) -> str:
        if descriptor.layer_type == "raster":
            return "DEM" if descriptor.geometry_type == "DEM" else "RasterLayer"
        if descriptor.layer_type == "vector":
            return descriptor.geometry_type or "VectorLayer"
        return "Table"

    @staticmethod
    def _crs_mode(crs: str | None) -> str | None:
        if not crs:
            return None
        value = crs.upper()
        return "geographic" if value.startswith(("EPSG:4", "EPSG:6")) else "projected"

    async def execute_operator(
        self,
        operator_id: str,
        request: OperatorExecutionRequest,
        *,
        user_id: str = "system",
        permissions: set[str] | None = None,
    ) -> dict[str, Any]:
        self._check_operator_permissions(operator_id, permissions)
        workflow = self.build_operator_workflow(operator_id, request, user_id=user_id)
        validation = self.workflows.validate(
            workflow,
            layers=request.selected_layers,
            permissions=permissions,
        )
        if not validation.valid:
            raise ValueError("; ".join(item.message for item in validation.errors))
        run = await self.workflows.execute(
            workflow,
            project_id=request.project_id,
            layers=request.selected_layers,
            permissions=permissions,
            confirmed=request.confirmed,
            task_id=request.task_id,
        )
        return {
            "operator_id": operator_id,
            "workflow_run_id": run.id,
            "status": run.status,
            "artifacts": run.artifacts,
            "layers": [item.model_dump() for item in run.layers],
            "error": run.error,
        }

    def _check_operator_permissions(self, operator_id: str, permissions: set[str] | None) -> None:
        if permissions is None or "*" in permissions:
            return
        missing = sorted(
            set(self.operators.get(operator_id).constraints.required_permissions) - permissions
        )
        if missing:
            raise PermissionError(f"missing operator permissions: {', '.join(missing)}")

    def evaluate(self, cases: list[EvaluationCase]) -> EvaluationReport:
        results: list[EvaluationCaseResult] = []
        for case in cases:
            plan = self.plan(
                SkillPlanRequest(
                    goal=case.goal,
                    project_id=case.project_id,
                    selected_layers=case.selected_layers,
                    parameters=case.parameters,
                )
            )
            correct = (
                None if case.expected_skill_id is None else plan.skill_id == case.expected_skill_id
            )
            results.append(
                EvaluationCaseResult(
                    id=case.id,
                    recognized=plan.skill_id is not None,
                    ready=plan.status == "ready",
                    expected_skill_id=case.expected_skill_id,
                    actual_skill_id=plan.skill_id,
                    correct_skill=correct,
                    missing_inputs=plan.missing_inputs,
                )
            )
        total = len(results)
        recognized = sum(item.recognized for item in results)
        ready = sum(item.ready for item in results)
        labelled = [item for item in results if item.correct_skill is not None]
        correct = sum(item.correct_skill is True for item in labelled)
        return EvaluationReport(
            total=total,
            recognized=recognized,
            ready=ready,
            correct_skill=correct,
            recognition_rate=recognized / total if total else 0,
            planning_success_rate=ready / total if total else 0,
            skill_accuracy=correct / len(labelled) if labelled else 0,
            cases=results,
        )

    @staticmethod
    def _inspect(run: Any, plan: SkillPlan) -> list[InspectionCheck]:
        terminal_ok = run.status in {"completed", "queued", "waiting_user"}
        all_nodes = bool(run.node_statuses) and all(
            status == "completed" for status in run.node_statuses.values()
        )
        if run.status in {"queued", "waiting_user"}:
            all_nodes = True
        output_present = bool(run.artifacts or run.layers)
        if run.status in {"queued", "waiting_user"}:
            output_present = True
        return [
            InspectionCheck(
                name="execution_status",
                passed=terminal_ok,
                message=f"工作流状态：{run.status}",
            ),
            InspectionCheck(
                name="all_nodes_completed",
                passed=all_nodes,
                message="节点均已完成或任务处于受控等待状态" if all_nodes else "存在未完成节点",
            ),
            InspectionCheck(
                name="output_artifact_present",
                passed=output_present,
                message="已产生结果或等待受控执行" if output_present else "未发现输出产物",
            ),
            InspectionCheck(
                name="project_scope",
                passed=run.project_id == plan.project_id,
                message="执行项目与规划项目一致",
            ),
        ]


operator_skill_service = OperatorSkillService()
