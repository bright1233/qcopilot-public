from __future__ import annotations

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


def test_chunk_review_can_edit_before_indexing() -> None:
    client = TestClient(app)
    base = client.post(
        "/api/v1/knowledge",
        json={"name": "Chunk review test", "project_id": "project_chunk_review"},
    )
    assert base.status_code == 200
    knowledge_id = base.json()["data"]["id"]
    encoded = base64.b64encode("# 控矿因素\n\nNE向断裂控制金矿化。".encode()).decode()
    try:
        uploaded = client.post(
            f"/api/v1/knowledge/{knowledge_id}/documents",
            json={
                "file_name": "review.md",
                "mime_type": "text/markdown",
                "content_base64": encoded,
                "review_before_index": True,
            },
        )
        assert uploaded.status_code == 200
        result = uploaded.json()["data"]
        assert result["status"] == "waiting_review"
        document_id = result["document_id"]
        segments = client.get(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/segments"
        ).json()["data"]["items"]
        assert segments and segments[0]["embedding_status"] == "pending"
        snapshot = client.get(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/chunks/review"
        )
        assert snapshot.status_code == 200
        assert snapshot.json()["data"]["summary"]["pending_index"] >= 1
        segment_id = segments[0]["id"]
        edited = client.patch(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/segments/{segment_id}",
            json={"content": "人工修订：NE向断裂控制金矿化。", "heading_path": ["人工审核"]},
        )
        assert edited.status_code == 200
        assert edited.json()["data"]["embedding_status"] == "pending"
        confirmed = client.post(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/chunks/review/confirm",
            json={},
        )
        assert confirmed.status_code == 200
        assert confirmed.json()["data"]["status"] == "ready"
        assert client.get(f"/api/v1/knowledge/{knowledge_id}/chunks").json()["data"]["total"] >= 1
        edited_after_publish = client.patch(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/segments/{segment_id}",
            json={"content": "再次修订：NE向断裂控制金矿化。"},
        )
        assert edited_after_publish.status_code == 200
        resumed = client.post(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/chunks/review/confirm",
            json={},
        )
        assert resumed.status_code == 200
        assert resumed.json()["data"]["status"] == "ready"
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
                    model.id == knowledge_id
                    if model is KnowledgeBase
                    else model.knowledge_base_id == knowledge_id
                )
                connection.execute(delete(model.__table__).where(condition))


def test_chunk_review_supports_split_merge_batch_and_optimistic_revision() -> None:
    client = TestClient(app)
    base = client.post(
        "/api/v1/knowledge",
        json={"name": "Chunk operation test", "project_id": "project_chunk_operations"},
    )
    assert base.status_code == 200
    knowledge_id = base.json()["data"]["id"]
    encoded = base64.b64encode(
        "# 断裂带\n\nNE向断裂控制金矿化，北西向构造切割矿体。".encode()
    ).decode()
    try:
        uploaded = client.post(
            f"/api/v1/knowledge/{knowledge_id}/documents",
            json={
                "file_name": "operations.md",
                "mime_type": "text/markdown",
                "content_base64": encoded,
                "review_before_index": True,
            },
        )
        assert uploaded.status_code == 200
        document_id = uploaded.json()["data"]["document_id"]
        original = client.get(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/segments"
        ).json()["data"]["items"][0]
        split = client.post(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/segments/split",
            json={
                "segment_id": original["id"],
                "contents": ["人工块一：NE向断裂控制金矿化。", "人工块二：北西向构造切割矿体。"],
                "expected_revision": original["review_revision"],
            },
        )
        assert split.status_code == 200
        children = split.json()["data"]["items"]
        assert len(children) == 2 and all(
            item["embedding_status"] == "pending" for item in children
        )
        merged = client.post(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/segments/merge",
            json={"segment_ids": [item["id"] for item in children]},
        )
        assert merged.status_code == 200
        merged_item = merged.json()["data"]["item"]
        assert "人工块一" in merged_item["content"] and merged_item["embedding_status"] == "pending"
        batch = client.post(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/segments/batch",
            json={
                "segment_ids": [merged_item["id"]],
                "enabled": False,
                "expected_revisions": {merged_item["id"]: 1},
            },
        )
        assert batch.status_code == 200
        assert batch.json()["data"]["items"][0]["enabled"] is False
        conflict = client.patch(
            f"/api/v1/knowledge/{knowledge_id}/documents/{document_id}/segments/{merged_item['id']}",
            json={"content": "过期编辑", "expected_revision": 1},
        )
        assert conflict.status_code == 409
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
                    model.id == knowledge_id
                    if model is KnowledgeBase
                    else model.knowledge_base_id == knowledge_id
                )
                connection.execute(delete(model.__table__).where(condition))
