from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_operator_and_skill_catalog_api_is_connected() -> None:
    operators = client.get("/api/v1/operator-skills/operators")
    skills = client.get("/api/v1/operator-skills/skills")

    assert operators.status_code == 200
    assert operators.json()["data"]["total"] >= 12
    assert "geological_modeling" in operators.json()["data"]["categories"]
    assert skills.status_code == 200
    assert skills.json()["data"]["total"] >= 5


def test_skill_plan_api_returns_structured_missing_input() -> None:
    response = client.post(
        "/api/v1/operator-skills/plan",
        json={
            "goal": "建立二维地层单元模型",
            "project_id": "project_001",
            "selected_layers": [],
            "parameters": {},
        },
    )

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["skill_id"] == "geology.stratigraphic_unit_modeling"
    assert payload["status"] == "needs_input"
    assert "stratigraphy" in payload["missing_inputs"]
