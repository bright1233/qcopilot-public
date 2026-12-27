from app.workflow.artifacts import ArtifactSecurityError, ArtifactStore, ResultLayerPublisher


def test_artifact_store_uses_managed_uri_and_preserves_provenance(tmp_path) -> None:
    store = ArtifactStore(tmp_path / "managed")
    artifact = store.put_bytes(
        b"geo-data",
        project_id="project_001",
        workflow_run_id="run_1",
        node_run_id="node_1",
        artifact_type="vector",
        file_format="geojson",
        provenance={"tool_name": "vector.buffer", "project_id": "project_001"},
    )
    assert artifact.ref.storage_uri.startswith("artifact://")
    assert "tmp_path" not in artifact.ref.storage_uri
    assert (
        store.get(artifact.ref.id, project_id="project_001").provenance["tool_name"]
        == "vector.buffer"
    )
    try:
        store.get(artifact.ref.id, project_id="project_002")
    except ArtifactSecurityError:
        pass
    else:
        raise AssertionError("cross-project artifact access should fail")


def test_result_layer_publisher_creates_openlayers_compatible_descriptor(tmp_path) -> None:
    artifact = ArtifactStore(tmp_path / "managed").put_bytes(
        b"x",
        project_id="project_001",
        workflow_run_id="run_1",
        node_run_id="node_1",
        artifact_type="vector",
        file_format="geojson",
    )
    layer = ResultLayerPublisher().publish(
        artifact,
        name="缓冲结果",
        layer_type="vector",
        geometry_type="Polygon",
        crs="EPSG:3857",
        bbox=[0, 0, 1, 1],
    )
    assert layer.id.startswith("workflow_layer_")
    assert layer.metadata["artifact_id"] == artifact.ref.id
    assert artifact.ref.layer_id == layer.id
