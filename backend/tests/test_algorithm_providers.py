from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.algorithm.imports import algorithm_import_drafts
from app.algorithm.providers import ProviderAlgorithm, QGISProcessProvider, provider_registry
from app.algorithm.providers.base import StaticProvider
from app.db.models import AlgorithmImportDraft


def test_provider_registry_exposes_safe_provider_capabilities() -> None:
    names = [item["name"] for item in provider_registry.capabilities()]
    assert names == ["gdal", "grass", "python", "saga"]


def test_static_provider_filters_discovered_manifests() -> None:
    provider = StaticProvider(
        "test",
        [ProviderAlgorithm("native:buffer", "Buffer", "geometry buffer", provider="test")],
    )
    assert provider.list_algorithms("buffer")[0].source_algorithm_id == "native:buffer"


def test_qgis_provider_does_not_execute_when_binary_is_missing() -> None:
    provider = QGISProcessProvider(Path("C:/missing/qgis_process.exe"))
    assert provider.capability().available is False
    assert provider.list_algorithms() == []


def test_qgis_provider_normalizes_help_contract(tmp_path: Path) -> None:
    executable = tmp_path / "qgis_process.bat"
    executable.write_text("stub", encoding="utf-8")
    provider = QGISProcessProvider(executable)
    provider._run_json = lambda _command: {  # type: ignore[method-assign]
        "qgis_version": "3.40.0",
        "algorithm_details": {"id": "native:buffer", "name": "Buffer"},
        "provider_details": {"name": "QGIS"},
        "parameters": {
            "INPUT": {
                "description": "Input layer",
                "optional": False,
                "is_destination": False,
                "type": {"id": "source"},
            },
            "DISTANCE": {
                "description": "Distance",
                "default_value": 10,
                "optional": False,
                "is_destination": False,
                "type": {"id": "distance"},
                "raw_definition": {"min": 0},
            },
            "OUTPUT": {"is_destination": True, "type": {"id": "sink"}},
        },
        "outputs": {"OUTPUT": {"description": "Buffered", "type": "outputVector"}},
    }

    item = provider.describe_algorithm("native:buffer")

    assert item.provider == "qgis"
    assert item.provider_version == "3.40.0"
    assert item.input_ports == [
        {
            "name": "INPUT",
            "data_type": "AnyVector",
            "required": True,
            "description": "Input layer",
        }
    ]
    assert item.output_ports[0]["data_type"] == "AnyVector"
    assert item.parameter_schema["properties"]["DISTANCE"]["default"] == 10


def test_provider_import_draft_is_persisted_but_not_executable() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    AlgorithmImportDraft.__table__.create(engine)
    discovered = ProviderAlgorithm(
        "native:buffer",
        "Buffer",
        provider="qgis",
        provider_version="3.40.0",
        input_ports=[{"name": "INPUT", "data_type": "AnyVector"}],
        output_ports=[{"name": "OUTPUT", "data_type": "AnyVector"}],
        parameter_schema={"type": "object"},
    )
    with Session(engine) as session:
        item = algorithm_import_drafts.create(session, discovered, owner_id="admin")
        values = algorithm_import_drafts.list(session, provider="qgis", status="pending")

    assert item["status"] == "pending"
    assert item["suggested_name"] == "qgis.native_buffer"
    assert values[0]["contract"]["source_algorithm_id"] == "native:buffer"
    assert "handler" not in values[0]["contract"]
