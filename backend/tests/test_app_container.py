from types import SimpleNamespace

from app.bootstrap.container import build_container


def test_container_builds_platform_readiness_without_opening_resources() -> None:
    settings = SimpleNamespace(
        rate_limit_enabled=True,
        is_production_runtime=True,
        runtime_diagnostics=lambda: {"status": "ready"},
    )
    copilot = SimpleNamespace(
        checkpoint_factory=SimpleNamespace(diagnostics=lambda: {"status": "ready"})
    )
    workflow = SimpleNamespace(
        diagnostics=lambda: {"platform": {"status": "ready"}}
    )
    limiter = SimpleNamespace(is_shared=True)

    container = build_container(
        settings=settings,
        copilot_orchestrator=copilot,
        workflow_service=workflow,
        rate_limiter=limiter,
    )

    assert container.workflow_service is workflow
    assert container.copilot_orchestrator is copilot
    assert container.rate_limiter is limiter
    assert container.platform_readiness.snapshot()["status"] == "ready"
