import pytest

from app.operator_skills.mcp_server import create_operator_mcp_server
from app.operator_skills.registry import OperatorInputError, operator_registry
from app.operator_skills.schemas import (
    EvaluationCase,
    OperatorExecutionRequest,
    SkillExecutionRequest,
    SkillPlanRequest,
)
from app.operator_skills.service import operator_skill_service
from app.tools.executor import ToolExecutor
from app.tools.registry import build_default_registry
from app.tools.schemas import ToolContext
from app.workflow.schemas import LayerDescriptor


def _faults() -> LayerDescriptor:
    return LayerDescriptor(
        id="layer_faults",
        project_id="project_001",
        name="区域断层",
        layer_type="vector",
        geometry_type="LineString",
        crs="EPSG:4326",
        fields={"name": "string"},
    )


def _anomalies() -> LayerDescriptor:
    return LayerDescriptor(
        id="layer_au_anomaly",
        project_id="project_001",
        name="Au地球化学异常",
        layer_type="vector",
        geometry_type="Polygon",
        crs="EPSG:4326",
        fields={"Au": "float"},
    )


def _strata() -> LayerDescriptor:
    return LayerDescriptor(
        id="layer_strata",
        project_id="project_001",
        name="地层面",
        layer_type="vector",
        geometry_type="Polygon",
        crs="EPSG:4490",
        fields={"formation": "string", "age": "string"},
    )


def test_operator_catalog_covers_six_categories_and_validates_schema() -> None:
    assert len(operator_registry.list()) >= 12
    assert set(operator_registry.categories()) == {
        "data_input",
        "preprocessing",
        "geological_modeling",
        "spatial_analysis",
        "visualization",
        "quality_control",
    }
    with pytest.raises(OperatorInputError) as exc_info:
        operator_registry.validate_input(
            "geology.fault_influence_zone",
            {"input_layer_id": "layer_faults", "distance": -1},
        )
    assert exc_info.value.errors[0]["validator"] == "exclusiveMinimum"


def test_operator_runtime_enforces_declared_geometry_and_project_scope() -> None:
    with pytest.raises(ValueError, match="geometry is not supported"):
        operator_skill_service.build_operator_workflow(
            "geology.fault_influence_zone",
            OperatorExecutionRequest(
                project_id="project_001",
                parameters={"input_layer_id": "polygon", "distance": 1000},
                selected_layers=[
                    LayerDescriptor(
                        id="polygon",
                        project_id="project_001",
                        layer_type="vector",
                        geometry_type="Polygon",
                        crs="EPSG:3857",
                    )
                ],
            ),
        )
    with pytest.raises(ValueError, match="another project"):
        operator_skill_service.build_operator_workflow(
            "spatial.buffer",
            OperatorExecutionRequest(
                project_id="project_001",
                parameters={"input_layer_id": "foreign", "distance": 1000},
                selected_layers=[
                    LayerDescriptor(
                        id="foreign",
                        project_id="project_999",
                        layer_type="vector",
                        geometry_type="Point",
                        crs="EPSG:3857",
                    )
                ],
            ),
        )


def test_prospectivity_skill_recognizes_completes_parameters_and_builds_valid_dag() -> None:
    plan = operator_skill_service.plan(
        SkillPlanRequest(
            goal="对断层做2km缓冲，提取 Au > 120 异常并筛选找矿远景区",
            project_id="project_001",
            selected_layers=[_faults(), _anomalies()],
        )
    )

    assert plan.status == "ready"
    assert plan.skill_id == "geology.prospectivity_screening"
    assert plan.validation and plan.validation.valid
    assert plan.workflow
    assert [item.tool_name for item in plan.workflow.nodes] == [
        "vector.reproject",
        "vector.buffer",
        "vector.select_by_attribute",
        "vector.intersection",
    ]
    completed = {item.name: item.value for item in plan.parameter_completions}
    assert completed["distance"] == 2000
    assert completed["expression"].lower() == "au > 120"


def test_skill_reports_missing_input_instead_of_inventing_layer() -> None:
    plan = operator_skill_service.plan(
        SkillPlanRequest(
            goal="根据断层和地化异常筛选找矿远景区",
            project_id="project_001",
            selected_layers=[_faults()],
        )
    )

    assert plan.status == "needs_input"
    assert "anomaly" in plan.missing_inputs
    assert plan.workflow is None


def test_stratigraphic_skill_resolves_field_from_layer_metadata() -> None:
    plan = operator_skill_service.plan(
        SkillPlanRequest(
            goal="建立二维地层单元模型",
            project_id="project_001",
            selected_layers=[_strata()],
        )
    )

    assert plan.status == "ready"
    assert plan.workflow
    assert plan.workflow.nodes[-1].params["by_field"] == "formation"


@pytest.mark.asyncio
async def test_ready_skill_executes_through_existing_workflow_confirmation_gate() -> None:
    layers = [_faults()]
    plan = operator_skill_service.plan(
        SkillPlanRequest(
            goal="对断层做1000米缓冲分析",
            project_id="project_001",
            selected_layers=layers,
        )
    )
    assert plan.status == "ready"

    result = await operator_skill_service.execute(
        SkillExecutionRequest(plan=plan, selected_layers=layers, confirmed=False)
    )

    assert result.status == "waiting_user"
    assert all(item.passed for item in result.checks)


@pytest.mark.asyncio
async def test_skill_execution_rejects_tampered_manual_workflow_provenance() -> None:
    plan = operator_skill_service.plan(
        SkillPlanRequest(
            goal="对断层做1000米缓冲分析",
            project_id="project_001",
            selected_layers=[_faults()],
        )
    )
    tampered = plan.model_copy(deep=True)
    tampered.workflow = tampered.workflow.model_copy(update={"source_type": "manual"})

    with pytest.raises(ValueError, match="AI-generated"):
        await operator_skill_service.execute(
            SkillExecutionRequest(plan=tampered, selected_layers=[_faults()])
        )


def test_default_agent_registry_contains_operator_skill_tools() -> None:
    registry = build_default_registry()
    assert "operator.skill.plan" in registry.list_ids()
    assert "operator.skill.execute" in registry.list_ids()
    assert registry.get("operator.skill.execute").definition.requires_confirmation is True
    assert registry.get("operator.skill.plan").definition.permissions == ["workflow.write"]
    assert registry.get("operator.skill.execute").definition.permissions == ["workflow.execute"]


@pytest.mark.asyncio
async def test_existing_workflow_generate_prefers_a_ready_domain_skill() -> None:
    result = await ToolExecutor(build_default_registry()).execute(
        "workflow.generate",
        {
            "message": "对断层做2km缓冲，结合Au异常筛选找矿远景区",
            "selected_layers": [_faults().model_dump(), _anomalies().model_dump()],
        },
        ToolContext(
            task_id="task_skill_integration",
            project_id="project_001",
            permissions=["workflow.write", "gis.vector.execute"],
        ),
        mode="workflow",
    )

    assert result.success is True
    assert result.data["skill_plan"]["skill_id"] == "geology.prospectivity_screening"
    assert result.data["validation"]["valid"] is True


def test_mcp_server_exposes_one_tool_per_operator() -> None:
    server = create_operator_mcp_server()
    tools = server._tool_manager.list_tools()
    assert len(tools) == len(operator_registry.list())
    assert {tool.name for tool in tools} >= {
        "operator.geology.fault_influence_zone",
        "operator.spatial.terrain_slope",
    }


def test_evaluation_report_calculates_recognition_and_skill_accuracy() -> None:
    report = operator_skill_service.evaluate(
        [
            EvaluationCase(
                id="case-1",
                goal="建立二维地层单元模型",
                project_id="project_001",
                selected_layers=[_strata()],
                expected_skill_id="geology.stratigraphic_unit_modeling",
            ),
            EvaluationCase(
                id="case-2",
                goal="执行尚未支持的任意任务",
                project_id="project_001",
            ),
        ]
    )
    assert report.total == 2
    assert report.recognition_rate == 0.5
    assert report.skill_accuracy == 1.0
