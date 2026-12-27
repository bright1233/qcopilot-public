import json

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _events(response_text: str) -> list[dict]:
    return [
        json.loads(line[6:])
        for line in response_text.splitlines()
        if line.startswith("data: ")
    ]


def test_confirm_resumes_same_task() -> None:
    initial = client.post(
        "/api/v1/copilot/chat/stream",
        json={
            "project_id": "project_001",
            "mode": "workflow",
            "message": "对断层做2km缓冲",
        },
    )
    initial_events = _events(initial.text)
    task_id = initial_events[0]["task_id"]
    assert initial_events[-1]["event"] == "user.confirmation.required"

    resumed = client.post(
        f"/api/v1/tasks/{task_id}/confirm", json={"approved": True, "payload": {}}
    )
    resumed_events = _events(resumed.text)
    assert resumed.status_code == 200
    assert resumed_events[0]["task_id"] == task_id
    assert resumed_events[-1]["event"] == "task.complete"
