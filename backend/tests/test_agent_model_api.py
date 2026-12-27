from fastapi.testclient import TestClient

from app.api.v1 import agent
from app.core.security import get_current_user
from app.main import app

client = TestClient(app)


def test_model_config_uses_documented_agent_prefix() -> None:
    response = client.get("/api/v1/agent/models/config")

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    assert {"providers", "roles", "retry"} <= body["data"].keys()


def test_model_test_uses_documented_agent_prefix() -> None:
    response = client.post(
        "/api/v1/agent/models/test",
        json={"provider": "mock", "role": "chat"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 0
    assert body["data"]["provider"] == "mock"


def test_production_model_config_hides_mock_provider(monkeypatch) -> None:
    monkeypatch.setattr(agent.settings, "runtime_profile", "production")
    app.dependency_overrides[get_current_user] = lambda: {
        "id": "user_test",
        "permissions": ["*"],
    }
    try:
        response = client.get("/api/v1/agent/models/config")
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 200
    body = response.json()["data"]
    assert all(item["name"] != "mock" for item in body["providers"])
    assert all(role["fallback_provider"] is None for role in body["roles"].values())


def test_production_model_test_rejects_mock_provider(monkeypatch) -> None:
    monkeypatch.setattr(agent.settings, "runtime_profile", "production")
    app.dependency_overrides[get_current_user] = lambda: {
        "id": "user_test",
        "permissions": ["*"],
    }
    try:
        response = client.post(
            "/api/v1/agent/models/test",
            json={"provider": "mock", "role": "chat"},
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)

    assert response.status_code == 403
