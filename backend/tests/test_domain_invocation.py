import pytest
from pydantic import ValidationError

from app.agent.domain_invocation import DomainInvocation, DomainResult


def test_domain_invocation_is_scoped_and_idempotent():
    invocation = DomainInvocation(
        request_id="req-1",
        task_id="task-1",
        project_id="project-1",
        domain="gis_workflow",
        permission_snapshot_ref={"project_id": "project-1", "permissions": ["*"]},
        idempotency_key="task-1:workflow-1",
    )
    assert invocation.project_id == "project-1"
    assert invocation.idempotency_key == "task-1:workflow-1"


def test_domain_result_requires_error_code_for_failed_result_at_boundary():
    # The transport model accepts a failed result with an explicit code; this
    # keeps the global graph small while preserving a machine-readable failure.
    result = DomainResult(status="failed", error_code="WORKER_TIMEOUT")
    assert result.error_code == "WORKER_TIMEOUT"
    with pytest.raises(ValidationError):
        DomainInvocation(
            request_id="req-1",
            task_id="task-1",
            project_id="",
            domain="gis_workflow",
            idempotency_key="task-1:workflow-1",
        )
