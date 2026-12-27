import base64

from fastapi.testclient import TestClient
from sqlalchemy import delete

import app.api.v1.knowledge as knowledge_api
from app.api.v1.knowledge import _engine
from app.db.models import (
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgePipelineRun,
    KnowledgeVersion,
)
from app.main import app


class _FakeQueue:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def send_task(self, task_name: str, **kwargs):
        self.calls.append({"task_name": task_name, **kwargs})
        return "celery-knowledge-async-1"

    def revoke_pending(self, task_id: str) -> None:
        self.calls.append({"task_name": "revoke", "task_id": task_id})


class _FailingQueue:
    def send_task(self, task_name: str, **kwargs):
        raise RuntimeError("broker down")


def test_knowledge_upload_can_be_queued_and_polled(monkeypatch) -> None:
    client = TestClient(app)
    created = client.post(
        "/api/v1/knowledge",
        json={"name": "Async knowledge test", "project_id": "project_stage5_async"},
    )
    assert created.status_code == 200
    knowledge_base_id = created.json()["data"]["id"]
    queue = _FakeQueue()
    monkeypatch.setattr(knowledge_api, "_queue_client", lambda: queue)
    encoded = base64.b64encode("# 异步分块\n\nNE 向断裂控制金矿化。".encode()).decode()
    try:
        response = client.post(
            f"/api/v1/knowledge/{knowledge_base_id}/documents?async=true",
            json={
                "file_name": "async.md",
                "mime_type": "text/markdown",
                "content_base64": encoded,
            },
        )
        assert response.status_code == 202
        data = response.json()["data"]
        assert data["status"] == "queued"
        assert data["task_id"] == "celery-knowledge-async-1"
        assert data["pipeline_run_id"]
        assert queue.calls[0]["task_name"] == "qcopilot.knowledge.ingest"

        status = client.get(
            f"/api/v1/knowledge/{knowledge_base_id}/documents/{data['document_id']}/indexing-status"
        )
        assert status.status_code == 200
        assert status.json()["data"]["status"] == "queued"
        assert status.json()["data"]["pipeline_run"]["status"] == "queued"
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


def test_knowledge_queue_failure_is_persisted(monkeypatch) -> None:
    client = TestClient(app)
    created = client.post(
        "/api/v1/knowledge",
        json={"name": "Async queue failure", "project_id": "project_stage5_async_failure"},
    )
    knowledge_base_id = created.json()["data"]["id"]
    monkeypatch.setattr(knowledge_api, "_queue_client", lambda: _FailingQueue())
    encoded = base64.b64encode(b"queue failure").decode()
    try:
        response = client.post(
            f"/api/v1/knowledge/{knowledge_base_id}/documents?async=true",
            json={"file_name": "failure.md", "content_base64": encoded},
        )
        assert response.status_code == 503
        with knowledge_api._session() as session:
            run = session.query(KnowledgePipelineRun).filter(
                KnowledgePipelineRun.knowledge_base_id == knowledge_base_id
            ).first()
            assert run is not None
            assert run.status == "failed"
            assert run.error_code == "queue_unavailable"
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


def test_queued_run_can_be_cancelled_and_retried(monkeypatch) -> None:
    client = TestClient(app)
    created = client.post(
        "/api/v1/knowledge",
        json={"name": "Async retry", "project_id": "project_stage5_async_retry"},
    )
    knowledge_base_id = created.json()["data"]["id"]
    queue = _FakeQueue()
    monkeypatch.setattr(knowledge_api, "_queue_client", lambda: queue)
    encoded = base64.b64encode(b"cancel and retry").decode()
    try:
        queued = client.post(
            f"/api/v1/knowledge/{knowledge_base_id}/documents?async=true",
            json={"file_name": "retry.md", "content_base64": encoded},
        )
        assert queued.status_code == 202
        queued_data = queued.json()["data"]
        cancelled = client.post(
            f"/api/v1/knowledge/{knowledge_base_id}/pipeline-runs/{queued_data['pipeline_run_id']}/cancel"
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["data"]["status"] == "cancelled"
        retried = client.post(
            f"/api/v1/knowledge/{knowledge_base_id}/pipeline-runs/{queued_data['pipeline_run_id']}/retry"
        )
        assert retried.status_code == 202
        assert retried.json()["data"]["status"] == "queued"
        assert retried.json()["data"]["pipeline_run_id"] != queued_data["pipeline_run_id"]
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
