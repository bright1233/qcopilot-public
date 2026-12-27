from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_stage4_data_source_catalog_and_schema_registry() -> None:
    sources = client.get("/api/v1/data-sources")
    assert sources.status_code == 200
    source = next(item for item in sources.json()["data"] if item["id"] == "stage4-postgis-local")
    assert source["read_only"] is True
    assert "connection_ref" not in source

    schema = client.get("/api/v1/data-sources/stage4-postgis-local/schema")
    assert schema.status_code == 200
    tables = {item["table"]: item for item in schema.json()["data"]["tables"]}
    assert {
        "admin_regions",
        "deposits",
        "faults",
        "geochem_samples",
        "prediction_zones",
    } <= set(tables)
    deposits = {item["column"]: item for item in tables["deposits"]["columns"]}
    assert deposits["geom"]["geometry_type"] == "POINT"
    assert deposits["geom"]["srid"] == 4490
    assert deposits["geom"]["spatial_index"] is True
    assert deposits["name"]["geometry_type"] is None


def test_stage4_schema_refresh_and_missing_source() -> None:
    refreshed = client.post(
        "/api/v1/data-sources/stage4-postgis-local/schema/refresh",
        json={"mode": "full"},
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["data"]["table_count"] >= 5
    assert refreshed.json()["data"]["column_count"] >= 31

    missing = client.get("/api/v1/data-sources/missing/schema")
    assert missing.status_code == 404
    assert missing.json()["code"] == 40400
