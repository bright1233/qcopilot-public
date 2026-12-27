from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from pytest import raises

from app.core.config import settings
from app.core.security import get_current_user
from app.main import app
from app.services.data_asset_storage import DataAssetStorage, DataAssetStorageError

client = TestClient(app)


def test_data_asset_storage_writes_checksum_and_resolves_managed_path(tmp_path: Path) -> None:
    storage = DataAssetStorage(tmp_path)

    metadata = storage.put_bytes(
        b"name,value\nA,15\n",
        asset_id="asset_upload_test",
        filename="samples.csv",
        content_type="text/csv",
    )

    assert metadata["filename"] == "samples.csv"
    assert metadata["content_type"] == "text/csv"
    assert metadata["size_bytes"] == 16
    assert len(metadata["checksum"]) == 64
    assert metadata["storage_uri"] == "data-asset://asset_upload_test"
    assert storage.path_for("asset_upload_test").read_text(encoding="utf-8") == "name,value\nA,15\n"


def test_data_asset_storage_rejects_oversized_content(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "data_asset_max_file_size_bytes", 4)
    storage = DataAssetStorage(tmp_path)

    with raises(DataAssetStorageError, match="size limit"):
        storage.put_bytes(
            b"12345",
            asset_id="asset_too_large",
            filename="too-large.bin",
            content_type="application/octet-stream",
        )


def test_data_asset_storage_resolves_preseeded_managed_filename(tmp_path: Path) -> None:
    source = tmp_path / "hongya_hazard_points_geojson.geojson"
    source.write_text('{"type":"FeatureCollection","features":[]}', encoding="utf-8")
    storage = DataAssetStorage(tmp_path)

    assert storage.path_for_asset(
        "hongya_hazard_points_geojson", "hongya_hazard_points_geojson.geojson"
    ) == source


def test_data_asset_storage_rejects_managed_filename_traversal(tmp_path: Path) -> None:
    storage = DataAssetStorage(tmp_path)

    with raises(DataAssetStorageError, match="invalid managed asset filename"):
        storage.path_for_asset("asset_safe", "..\\outside.csv")


def test_data_asset_upload_and_preview_are_real_file_backed() -> None:
    created = client.post(
        "/api/v1/data",
        json={
            "name": "上传测试样品",
            "type": "file",
            "source": "文件上传",
            "project_id": "project_001",
            "crs": "—",
            "tags": ["测试"],
        },
    )
    assert created.status_code == 200
    asset_id = created.json()["data"]["id"]

    uploaded = client.post(
        f"/api/v1/data/{asset_id}/upload",
        files={"file": ("samples.csv", b"name,value\nA,15\nB,21\n", "text/csv")},
    )
    assert uploaded.status_code == 200
    body = uploaded.json()["data"]
    assert body["size_bytes"] == 21
    assert body["checksum"]
    assert body["preview_available"] is True
    assert body["status"] == "uploaded"

    preview = client.get(f"/api/v1/data/{asset_id}/preview")
    assert preview.status_code == 200
    preview_body = preview.json()["data"]
    assert preview_body["available"] is True
    assert preview_body["columns"] == ["name", "value"]
    assert preview_body["rows"] == [["A", "15"], ["B", "21"]]

    downloaded = client.get(f"/api/v1/data/{asset_id}/download")
    assert downloaded.status_code == 200
    assert downloaded.content == b"name,value\nA,15\nB,21\n"


def test_data_asset_upload_rejects_cross_project_asset(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.api.v1.data.governance_repository.list_project_ids_for_user",
        lambda _user_id: ["project_001"],
    )
    app.dependency_overrides[get_current_user] = lambda: {
        "id": "user_limited",
        "role": "analyst",
        "permissions": [],
    }
    try:
        response = client.post(
            "/api/v1/data/data-004/upload",
            files={"file": ("unauthorized.csv", b"a,b\n1,2\n", "text/csv")},
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert response.status_code == 403
