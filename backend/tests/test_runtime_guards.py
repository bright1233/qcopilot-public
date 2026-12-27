from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.metrics import metrics_registry
from app.main import app, rate_limiter

client = TestClient(app)


def test_capability_endpoint_accepts_configured_worker_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "capability_token", "capability-secret-for-tests")

    denied = client.get("/capability")
    allowed = client.get(
        "/capability",
        headers={"X-QCopilot-Capability-Token": "capability-secret-for-tests"},
    )

    assert denied.status_code == 401
    assert allowed.status_code == 200


def test_api_rate_limit_returns_retry_after(monkeypatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_requests_per_window", 1)
    rate_limiter._hits.clear()

    first = client.get("/api/v1/projects")
    second = client.get("/api/v1/projects")

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.headers["Retry-After"]
    assert second.json()["code"] == 42900


def test_http_response_and_rejection_metrics_are_emitted(monkeypatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    monkeypatch.setattr(settings, "rate_limit_requests_per_window", 1)
    rate_limiter._hits.clear()

    first = client.get("/api/v1/projects")
    second = client.get("/api/v1/projects")
    rendered = metrics_registry.render_prometheus()

    assert first.status_code == 200
    assert second.status_code == 429
    assert (
        'qcopilot_http_responses_total{method="GET",path="/api/v1/projects",status_class="2xx"}'
        in rendered
    )
    assert (
        'qcopilot_http_responses_total{method="GET",path="/api/v1/projects",status_class="4xx"}'
        in rendered
    )
    assert (
        'qcopilot_http_rejections_total{path="/api/v1/projects",reason="rate_limit_exceeded"}'
        in rendered
    )


def test_metrics_accepts_standard_bearer_auth_in_production(monkeypatch) -> None:
    monkeypatch.setattr(settings, "runtime_profile", "production")
    monkeypatch.setattr(settings, "capability_token", "metrics-secret")

    response = client.get("/metrics", headers={"Authorization": "Bearer metrics-secret"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
