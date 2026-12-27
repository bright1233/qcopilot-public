from app.main import app


def test_retired_centers_are_not_registered_in_public_api() -> None:
    # FastAPI 0.135+ stores included routers lazily as ``_IncludedRouter``
    # objects.  OpenAPI is the flattened public HTTP contract clients consume.
    paths = set(app.openapi()["paths"])
    assert not any("/memories" in path for path in paths)
    # Mission is a first-class managed runtime surface from Phase 4 onward.
    assert "/api/v1/missions" in paths
    assert "/api/v1/missions/runs/{run_id}/events/stream" in paths
    assert not any("/agent-traces" in path for path in paths)
    assert not any(
        path == "/api/v1/evaluations" or path.startswith("/api/v1/evaluations/")
        for path in paths
    )
