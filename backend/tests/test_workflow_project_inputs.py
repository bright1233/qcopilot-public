from app.workflow.project_inputs import ProjectLayerInputResolver, workflow_layer_ids
from app.workflow.schemas import WorkflowDefinition


class _Result:
    def __init__(self, rows=None, scalar=None):
        self._rows = rows or []
        self._scalar = scalar

    def all(self):
        return self._rows

    def scalar_one(self):
        return self._scalar


class _Connection:
    def execute(self, statement, params=None):
        if "information_schema" in str(statement):
            return _Result([("danger_level", "character varying"), ("geom", "USER-DEFINED")])
        return _Result(scalar=249)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _Engine:
    def connect(self):
        return _Connection()


class _Governance:
    def get_workflow_layer_binding(self, project_id, layer_id):
        if layer_id != "layer_hongya_hazard_points":
            return None
        return {
            "project_id": project_id,
            "layer_id": layer_id,
            "name": "洪雅县地质灾害隐患点",
            "layer_type": "vector",
            "geometry_type": "Point",
            "storage_kind": "postgis",
            "schema": "qcopilot_stage4",
            "table": "hongya_hazard_points",
            "data_source_id": "source_hongya_postgis",
        }


def test_workflow_layer_ids_collects_node_and_workflow_input_refs():
    definition = WorkflowDefinition.model_validate(
        {
            "workflow_id": "wf_test",
            "name": "test",
            "project_id": "project_test",
            "inputs": [
                {
                    "name": "boundary",
                    "data_type": "VectorLayer",
                    "layer": {
                        "id": "boundary",
                        "project_id": "project_test",
                        "layer_type": "vector",
                    },
                }
            ],
            "nodes": [
                {
                    "id": "n1",
                    "tool_name": "vector.buffer",
                    "inputs": {"input": {"layer_id": "hazards"}},
                    "params": {"distance": 1},
                }
            ],
        }
    )
    assert workflow_layer_ids(definition) == ["hazards", "boundary"]


def test_project_layer_descriptor_uses_governed_postgis_binding(monkeypatch):
    monkeypatch.setattr("app.workflow.project_inputs.build_engine", lambda _url: _Engine())
    resolver = ProjectLayerInputResolver(governance=_Governance(), stage4_database_url="unused")
    descriptor = resolver.resolve_descriptors(
        "project_hongya_geohazard", ["layer_hongya_hazard_points"]
    )[0]
    assert descriptor.storage_uri == "postgis://qcopilot_stage4/hongya_hazard_points"
    assert descriptor.feature_count == 249
    assert descriptor.fields == {"danger_level": "character varying"}
    assert descriptor.metadata["read_only"] is True


def test_project_layer_resolution_fails_closed_for_unknown_layer():
    resolver = ProjectLayerInputResolver(governance=_Governance(), stage4_database_url="unused")
    try:
        resolver.resolve_descriptors("project_hongya_geohazard", ["not_governed"])
    except ValueError as exc:
        assert "not_governed" in str(exc)
    else:  # pragma: no cover - assertion branch
        raise AssertionError("unknown layer must fail closed")


def test_workflow_artifact_raster_descriptor_preserves_validation_metadata():
    resolver = ProjectLayerInputResolver(governance=_Governance(), stage4_database_url="unused")
    descriptor = resolver._artifact_descriptor(
        {
            "project_id": "project_hongya_geohazard",
            "layer_id": "workflow_layer_raster",
            "name": "坡度中间结果",
            "layer_type": "raster",
            "geometry_type": "Raster",
            "crs": "EPSG:32648",
            "format": "tif",
            "storage_uri": "artifact://artifact-raster",
            "artifact_id": "artifact-raster",
            "metadata": {
                "width": 10,
                "height": 8,
                "band_count": 1,
                "dtype": "float32",
                "nodata": -9999,
                "resolution_x": 30,
                "resolution_y": 30,
                "crs": "EPSG:32648",
                "bbox": [0, 0, 300, 240],
            },
        }
    )
    assert descriptor.raster is not None
    assert descriptor.raster.width == 10
    assert descriptor.raster.crs == "EPSG:32648"
