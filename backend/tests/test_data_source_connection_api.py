from fastapi.testclient import TestClient

from app.api.v1 import data_sources
from app.main import app
from app.repositories.factory import governance_repository

client = TestClient(app)


class _FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, statement):
        assert str(statement) == "select 1"
        return None


class _FakeEngine:
    def connect(self):
        return _FakeConnection()

    def dispose(self):
        return None


def test_data_source_connection_test_returns_safe_healthy_result(monkeypatch) -> None:
    monkeypatch.setattr(
        governance_repository,
        "get_data_source",
        lambda source_id: {
            "id": source_id,
            "name": "stage4",
            "status": "active",
            "project_scope": [],
        },
    )
    monkeypatch.setattr(
        data_sources.DataSourceCatalog,
        "connection_url",
        lambda self, source_id: "postgresql+psycopg://not-returned",
    )
    monkeypatch.setattr(data_sources, "create_engine", lambda *args, **kwargs: _FakeEngine())

    response = client.post("/api/v1/data-sources/source_stage4/connection-test")

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["data_source_id"] == "source_stage4"
    assert body["status"] == "healthy"
    assert body["message"] == "数据源连接正常"
    assert "connection_ref" not in body


def test_disabled_data_source_connection_test_does_not_connect(monkeypatch) -> None:
    monkeypatch.setattr(
        governance_repository,
        "get_data_source",
        lambda _source_id: {
            "id": "source_disabled",
            "name": "disabled",
            "status": "disabled",
            "project_scope": [],
        },
    )
    called = False

    def fail_if_called(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("disabled data source must not be connected")

    monkeypatch.setattr(data_sources, "create_engine", fail_if_called)

    response = client.post("/api/v1/data-sources/source_disabled/connection-test")

    assert response.status_code == 200
    assert response.json()["data"]["status"] == "disabled"
    assert called is False
