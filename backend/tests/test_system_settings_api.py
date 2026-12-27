from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1 import system_settings
from app.db.base import Base
from app.main import app


def test_system_settings_are_read_and_persisted(tmp_path, monkeypatch) -> None:
    database_url = f"sqlite:///{tmp_path / 'system-settings.db'}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(system_settings, "_session_factory", lambda: factory)

    with TestClient(app) as client:
        response = client.get("/api/v1/system/settings")
        assert response.status_code == 200
        assert response.json()["data"]["values"]["autosave_interval_seconds"] == 30

        response = client.patch(
            "/api/v1/system/settings",
            json={"values": {"autosave_interval_seconds": 120, "task_status_bar_enabled": False}},
        )
        assert response.status_code == 200

        response = client.get("/api/v1/system/settings")
        assert response.json()["data"]["values"] == {
            "task_status_bar_enabled": False,
            "autosave_interval_seconds": 120,
            "dangerous_confirmation_mode": "mandatory",
        }


def test_system_settings_reject_invalid_values_with_validation_error(tmp_path, monkeypatch) -> None:
    database_url = f"sqlite:///{tmp_path / 'invalid-system-settings.db'}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(system_settings, "_session_factory", lambda: factory)

    with TestClient(app) as client:
        response = client.patch(
            "/api/v1/system/settings",
            json={"values": {"autosave_interval_seconds": 1}},
        )

    assert response.status_code == 422
    assert "between 5 and 3600" in response.json()["detail"]
