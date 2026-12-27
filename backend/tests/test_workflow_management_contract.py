from fastapi.testclient import TestClient

from app.api.v1 import workflows
from app.main import app
from app.workflow.schemas import WorkflowDefinition, WorkflowNode, WorkflowOutput

client = TestClient(app)


def _definition(workflow_id: str = "workflow_contract") -> WorkflowDefinition:
    return WorkflowDefinition(
        workflow_id=workflow_id,
        name="合同工作流",
        description="管理操作契约测试",
        project_id="project_001",
        nodes=[WorkflowNode(id="node_1", tool_name="data.query", label="查询")],
    )


class _WorkflowServiceStub:
    persistence = object()

    def __init__(self) -> None:
        self.definition = _definition()

    def get_record(self, workflow_id: str, *, include_archived: bool = False):
        if workflow_id != self.definition.workflow_id:
            return None
        status = "archived" if include_archived else "draft"
        return {"definition": self.definition, "status": status}

    def copy(self, workflow_id: str, *, created_by: str):
        if workflow_id != self.definition.workflow_id:
            return None
        return self.definition.model_copy(
            update={
                "workflow_id": "workflow_contract_copy",
                "name": "合同工作流（副本）",
                "created_by": created_by,
            }
        )

    def publish(self, workflow_id: str):
        return self.definition if workflow_id == self.definition.workflow_id else None

    def restore(self, workflow_id: str):
        return self.definition if workflow_id == self.definition.workflow_id else None


def test_workflow_management_routes_return_real_resource_contract(monkeypatch) -> None:
    service = _WorkflowServiceStub()
    monkeypatch.setattr(workflows, "workflow_service", service)

    copied = client.post("/api/v1/workflows/workflow_contract/copy")
    published = client.post("/api/v1/workflows/workflow_contract/publish")
    restored = client.post("/api/v1/workflows/workflow_contract/restore")

    assert copied.status_code == 200
    assert copied.json()["data"]["id"] == "workflow_contract_copy"
    assert published.status_code == 200
    assert published.json()["data"]["status"] == "published"
    assert restored.status_code == 200
    assert restored.json()["data"]["status"] == "draft"


def test_workflow_list_contract_exposes_archived_query_parameter() -> None:
    parameter_names = {
        item["name"]
        for item in app.openapi()["paths"]["/api/v1/workflows"]["get"]["parameters"]
    }
    assert "include_archived" in parameter_names


def test_workflow_detail_preserves_output_configuration(monkeypatch) -> None:
    definition = _definition().model_copy(
        update={
            "metadata": {"output_mode": "explicit"},
            "outputs": [
                WorkflowOutput(
                    name="final_result",
                    data_type="Artifact",
                    source_node_id="node_1",
                    source_port="output",
                )
            ],
        }
    )
    service = _WorkflowServiceStub()
    service.definition = definition
    monkeypatch.setattr(workflows, "workflow_service", service)

    response = client.get("/api/v1/workflows/workflow_contract")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["metadata"]["output_mode"] == "explicit"
    assert data["outputs"][0]["name"] == "final_result"
