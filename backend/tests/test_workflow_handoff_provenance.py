from app.api.v1.workflow_engine import WorkflowDraftCreateRequest
from app.workflow.execution import WorkflowExecutionMixin
from app.workflow.schemas import WorkflowDefinition, WorkflowNode


def _definition() -> WorkflowDefinition:
    return WorkflowDefinition(
        workflow_id="handoff_provenance",
        name="规划交接",
        project_id="project_001",
        nodes=[WorkflowNode(id="node", tool_name="raster.slope")],
        metadata={"planning_audit_id": "planning_test_001"},
    )


def test_draft_contract_accepts_planning_audit_id() -> None:
    payload = WorkflowDraftCreateRequest(
        project_id="project_001",
        workflow=_definition(),
        planning_audit_id="planning_test_001",
    )
    assert payload.planning_audit_id == "planning_test_001"


def test_execution_context_retains_planning_audit_provenance() -> None:
    context = WorkflowExecutionMixin._execution_context(
        _definition(), executor="celery", worker_task_id="task-1"
    )
    assert context == {
        "executor": "celery",
        "planning_audit_id": "planning_test_001",
        "worker_task_id": "task-1",
    }
