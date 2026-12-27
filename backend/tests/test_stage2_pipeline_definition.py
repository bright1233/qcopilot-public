from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.api.v1.knowledge import _engine
from app.db.models import KnowledgeBase
from app.main import app


def test_pipeline_definition_registry_validation_and_optimistic_revision() -> None:
    client = TestClient(app)
    created = client.post(
        "/api/v1/knowledge",
        json={"name": "Stage2 Pipeline API", "project_id": "project_stage2_pipeline"},
    )
    assert created.status_code == 200
    knowledge_id = created.json()["data"]["id"]
    try:
        registry = client.get("/api/v1/knowledge/pipeline-node-types")
        assert registry.status_code == 200
        assert {item["type"] for item in registry.json()["data"]} >= {
            "parse.document",
            "chunk.text",
            "publish.version",
        }

        current = client.get(f"/api/v1/knowledge/{knowledge_id}/pipeline-definition")
        assert current.status_code == 200
        definition = current.json()["data"]
        assert definition["revision"] == 1
        assert len(definition["nodes"]) >= 10

        invalid = {
            **definition,
            "edges": [
                {
                    "source": "node_1",
                    "target": "node_1",
                    "source_port": "document",
                    "target_port": "document",
                }
            ],
        }
        validation = client.post("/api/v1/knowledge/pipeline-definitions/validate", json=invalid)
        assert validation.status_code == 200
        assert validation.json()["data"]["valid"] is False
        assert any(item["code"] == "cycle" for item in validation.json()["data"]["issues"])

        preview = client.post(
            "/api/v1/knowledge/pipeline-definitions/preview",
            json={
                "definition": definition,
                "node_id": "node_5",
                "sample_text": "NE 向断裂控制金矿化。",
            },
        )
        assert preview.status_code == 200
        assert preview.json()["data"]["index_written"] is False
        assert preview.json()["data"]["estimated_chunks"] >= 1

        saved = client.put(
            f"/api/v1/knowledge/{knowledge_id}/pipeline-definition",
            json={"definition": definition, "expected_revision": 1},
        )
        assert saved.status_code == 200
        assert saved.json()["data"]["revision"] == 2

        conflict = client.put(
            f"/api/v1/knowledge/{knowledge_id}/pipeline-definition",
            json={"definition": definition, "expected_revision": 1},
        )
        assert conflict.status_code == 409
    finally:
        with _engine().begin() as connection:
            connection.execute(
                delete(KnowledgeBase.__table__).where(KnowledgeBase.id == knowledge_id)
            )
