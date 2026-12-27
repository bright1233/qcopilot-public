import json

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "qcopilot-backend"}


def test_capability_route_has_legacy_api_v1_alias() -> None:
    root = client.get("/capability")
    versioned = client.get("/api/v1/capability")
    assert root.status_code == 200
    assert versioned.status_code == 200
    assert versioned.json()["contract_version"] == root.json()["contract_version"]


def test_readiness_includes_copilot_checkpoint_status() -> None:
    response = client.get("/ready")
    body = response.json()
    assert response.status_code in {200, 503}
    assert body["copilot"]["mode"] in {"memory", "postgres"}
    assert body["copilot"]["status"] in {"ready", "unavailable"}


def test_projects_and_request_id() -> None:
    response = client.get(
        "/api/v1/projects",
        headers={"X-Request-ID": "req_test_project", "X-Trace-ID": "trace_test_project"},
    )
    body = response.json()
    assert response.status_code == 200
    assert body["code"] == 0
    assert body["data"]["items"][0]["id"] == "project_001"
    assert body["request_id"] == "req_test_project"
    assert body["trace_id"] == "trace_test_project"
    assert response.headers["X-Request-ID"] == "req_test_project"
    assert response.headers["X-Trace-ID"] == "trace_test_project"


def test_layers_data_and_knowledge() -> None:
    layers = client.get("/api/v1/projects/project_001/layers").json()
    assets = client.get("/api/v1/data?type=矢量图层").json()
    documents = client.get("/api/v1/knowledge/kb_7f8e2b9a/documents").json()
    assert layers["data"]["groups"]
    assert assets["data"]["total"] == 3
    assert documents["data"]["items"][0]["id"] == "doc-001"


def test_data_catalog_can_be_scoped_to_current_project() -> None:
    assets = client.get("/api/v1/data?project_id=project_002")
    summary = client.get("/api/v1/data/summary?project_id=project_002")

    assert assets.status_code == 200
    assert summary.status_code == 200
    assert assets.json()["data"]["total"] == 1
    assert {item["project_id"] for item in assets.json()["data"]["items"]} == {"project_002"}
    assert summary.json()["data"] == {
        "total": 1,
        "vector": 0,
        "raster": 1,
        "files": 0,
        "services": 0,
    }


def test_knowledge_catalog_respects_project_scope_in_demo_repository() -> None:
    response = client.get("/api/v1/knowledge?project_id=project_002")
    assert response.status_code == 200
    assert all(
        item["project_id"] == "project_002" for item in response.json()["data"]["items"]
    )


def test_workflow_catalog_respects_project_scope_in_demo_repository() -> None:
    project_workflows = client.get("/api/v1/workflows?project_id=project_001")
    empty_project = client.get("/api/v1/workflows?project_id=project_002")

    assert project_workflows.status_code == 200
    assert empty_project.status_code == 200
    assert project_workflows.json()["data"]["total"] == 4
    assert empty_project.json()["data"]["total"] == 0
    assert all(
        item["project_id"] == "project_001"
        for item in project_workflows.json()["data"]["items"]
    )


def test_project_layer_display_state_is_persisted() -> None:
    response = client.patch(
        "/api/v1/projects/project_001/layers/base-terrain",
        json={"visible": False, "opacity": 0.4},
    )
    assert response.status_code == 200
    assert response.json()["data"]["visible"] is False
    assert response.json()["data"]["opacity"] == 0.4

    restored = client.patch(
        "/api/v1/projects/project_001/layers/base-terrain",
        json={"visible": True, "opacity": 1},
    )
    assert restored.status_code == 200


def test_not_found_error_envelope() -> None:
    response = client.get("/api/v1/projects/does-not-exist")
    body = response.json()
    assert response.status_code == 404
    assert body["code"] == 40400
    assert body["request_id"].startswith("req_")


def test_workflow_task_and_cancel() -> None:
    created = client.post(
        "/api/v1/workflows/workflow_001/execute", json={"project_id": "project_001"}
    ).json()["data"]
    cancelled = client.post(f"/api/v1/tasks/{created['id']}/cancel").json()["data"]
    assert created["status"] == "pending"
    assert cancelled["status"] == "cancelled"


def test_copilot_sse_sequence_and_completion() -> None:
    response = client.post(
        "/api/v1/copilot/chat/stream",
        json={
            "project_id": "project_001",
            "mode": "auto",
            "message": "查询胶东地区成矿概率大于0.6的区域",
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    envelopes = [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    assert envelopes
    assert [item["sequence"] for item in envelopes] == list(range(1, len(envelopes) + 1))
    events = [item["event"] for item in envelopes]
    assert events[0] == "task.start"
    assert "layer.created" in events
    assert events[-1] == "task.complete"


def test_copilot_rejects_missing_project_context() -> None:
    response = client.post(
        "/api/v1/copilot/chat/stream",
        json={"mode": "chat", "message": "你好"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == 42200
