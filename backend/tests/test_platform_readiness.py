from types import SimpleNamespace

from app.platform.readiness.service import PlatformReadinessService


def _service(*, shared: bool, production: bool = True) -> PlatformReadinessService:
    return PlatformReadinessService(
        workflow_diagnostics=lambda: {
            "platform": {"status": "ready"},
            "readiness_contract_version": "test.v1",
            "capability_snapshot_checked_at": "2026-09-10T00:00:00Z",
            "capabilities": [{"capability_id": "postgresql"}],
            "workers": [{"worker_name": "test-worker"}],
        },
        copilot_diagnostics=lambda: {"status": "ready"},
        runtime_diagnostics=lambda: {"status": "ready"},
        rate_limiter=SimpleNamespace(is_shared=shared),
        rate_limit_enabled=True,
        production_runtime=production,
    )


def test_platform_readiness_requires_shared_limiter_in_production() -> None:
    assert _service(shared=False).snapshot()["status"] == "not_ready"
    assert _service(shared=True).snapshot()["status"] == "ready"


def test_platform_capability_projection_preserves_contract() -> None:
    payload = _service(shared=True).capabilities()
    assert payload == {
        "contract_version": "test.v1",
        "checked_at": "2026-09-10T00:00:00Z",
        "capabilities": [{"capability_id": "postgresql"}],
        "workers": [{"worker_name": "test-worker"}],
    }
