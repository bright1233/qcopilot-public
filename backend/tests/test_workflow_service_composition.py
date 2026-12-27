from app.workflow.diagnostics import WorkflowDiagnosticsMixin
from app.workflow.execution import WorkflowExecutionMixin
from app.workflow.repository import WorkflowRepositoryMixin
from app.workflow.service import GISDispatcher, WorkflowRunState, WorkflowService
from app.workflow.state import WorkflowRunState as SharedWorkflowRunState

EXPECTED_METHOD_OWNERS = {
    "diagnostics": WorkflowDiagnosticsMixin,
    "save": WorkflowRepositoryMixin,
    "get_run": WorkflowRepositoryMixin,
    "generate": WorkflowExecutionMixin,
    "validate": WorkflowExecutionMixin,
    "execute": WorkflowExecutionMixin,
    "resume": WorkflowExecutionMixin,
}


def test_workflow_state_export_is_compatible() -> None:
    assert WorkflowRunState is SharedWorkflowRunState
    assert GISDispatcher.__name__ == "GISDispatcher"


def test_workflow_service_facade_owns_legacy_methods() -> None:
    for method_name, owner in EXPECTED_METHOD_OWNERS.items():
        assert getattr(WorkflowService, method_name) is getattr(owner, method_name)
    assert WorkflowService.__init__ is not object.__init__


def test_gis_local_state_uses_versioned_domain_namespace() -> None:
    class Run:
        local_state = {}

    run = Run()
    first = WorkflowExecutionMixin._set_gis_local_state(
        run,
        "validate",
        plan_hash="plan-1",
        replan_count=0,
    )
    second = WorkflowExecutionMixin._set_gis_local_state(
        run,
        "execute_dag",
        replan_count=1,
    )

    assert first["gis"]["phase"] == "validate"
    assert second["gis"]["phase"] == "execute_dag"
    assert second["gis"]["version"] == 2
    assert second["gis"]["plan_hash"] == "plan-1"
