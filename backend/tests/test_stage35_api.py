import json
import uuid

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _events(response_text: str) -> list[dict]:
    return [
        json.loads(line[6:])
        for line in response_text.splitlines()
        if line.startswith("data: ")
    ]


def test_task_events_and_conversation_messages_are_recoverable() -> None:
    conversation_id = f"conv_api_{uuid.uuid4().hex[:8]}"
    response = client.post(
        "/api/v1/copilot/chat/stream",
        json={
            "project_id": "project_001",
            "mode": "workflow",
            "conversation_id": conversation_id,
            "message": "对断层做2km缓冲",
        },
    )
    events = _events(response.text)
    task_id = events[0]["task_id"]
    stored_events = client.get(f"/api/v1/tasks/{task_id}/events").json()["data"]["items"]
    assert [item["sequence"] for item in stored_events] == list(
        range(1, len(stored_events) + 1)
    )

    messages = client.get(f"/api/v1/conversations/{conversation_id}/messages").json()
    assert messages["data"]["items"][0]["content"] == "对断层做2km缓冲"
    snapshot = client.get(f"/api/v1/conversations/{conversation_id}/snapshot").json()["data"]
    assert snapshot["conversation"]["id"] == conversation_id
    assert snapshot["active_task"]["id"] == task_id
    assert snapshot["events"]
    assert client.get("/api/v1/projects/project_001/conversations").status_code == 200

    resumed = client.post(f"/api/v1/tasks/{task_id}/confirm", json={"decision": "approve"})
    assert _events(resumed.text)[-1]["event"] == "task.complete"
    duplicate = client.post(f"/api/v1/tasks/{task_id}/confirm", json={"decision": "approve"})
    assert _events(duplicate.text)[-1]["event"] == "task.complete"
    assert client.get(f"/api/v1/tasks/{task_id}/tool-calls").status_code == 200
