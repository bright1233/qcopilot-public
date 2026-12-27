import base64

from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.api.v1.knowledge import _engine
from app.db.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgePipelineRun,
    KnowledgeVersion,
)
from app.main import app


def test_stage5_knowledge_api_upload_and_retrieval() -> None:
    client = TestClient(app)
    response = client.post(
        "/api/v1/knowledge",
        json={"name": "Stage5 API test", "project_id": "project_stage5_api_test"},
    )
    assert response.status_code == 200
    knowledge_base_id = response.json()["data"]["id"]
    patched = client.patch(
        f"/api/v1/knowledge/{knowledge_base_id}",
        json={
            "description": "真实配置写入测试",
            "retrieval_config": {"top_k": 6},
            "chunk_config": {"strategy": "fixed", "size": 640},
        },
    )
    assert patched.status_code == 200
    assert patched.json()["data"]["retrieval_config"]["top_k"] == 6
    assert patched.json()["data"]["chunk_config"]["size"] == 640
    content = "# 构造控矿因素\n\nNE向断裂控制金矿化，样品 Au 品位为 3.2 g/t。"
    encoded = base64.b64encode(content.encode()).decode()
    try:
        uploaded = client.post(
            f"/api/v1/knowledge/{knowledge_base_id}/documents",
            json={
                "file_name": "stage5-api.md",
                "mime_type": "text/markdown",
                "content_base64": encoded,
            },
        )
        assert uploaded.status_code == 200
        assert uploaded.json()["data"]["status"] == "ready"
        chunks = client.get(f"/api/v1/knowledge/{knowledge_base_id}/chunks").json()["data"]
        assert chunks["total"] >= 1
        retrieval = client.post(
            f"/api/v1/knowledge/{knowledge_base_id}/retrieval-test",
            json={"query": "Au 品位受什么构造控制？", "top_k": 5},
        )
        assert retrieval.status_code == 200
        stages = retrieval.json()["data"]["stages"]
        assert stages[0]["count"] >= 1
        assert retrieval.json()["data"]["evidences"]
        no_answer = client.post(
            f"/api/v1/knowledge/{knowledge_base_id}/retrieval-test",
            json={"query": "ZK999 不存在的钻孔记录", "top_k": 5},
        )
        assert no_answer.status_code == 200
        assert no_answer.json()["data"]["evidences"] == []
    finally:
        with _engine().begin() as connection:
            for model in (
                KnowledgeChunk,
                KnowledgePipelineRun,
                KnowledgeDocument,
                KnowledgeVersion,
                KnowledgeBase,
            ):
                condition = (
                    model.id == knowledge_base_id
                    if model is KnowledgeBase
                    else model.knowledge_base_id == knowledge_base_id
                )
                connection.execute(delete(model.__table__).where(condition))
