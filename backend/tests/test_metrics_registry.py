from app.core.metrics import MetricsRegistry


def test_metrics_registry_exposes_bounded_latency_percentiles() -> None:
    registry = MetricsRegistry()
    for value in range(1, 101):
        registry.observe("qcopilot_test_latency_ms", value, labels={"route": "/ready"})

    rendered = registry.render_prometheus()
    assert 'qcopilot_test_latency_ms_count{route="/ready"} 100' in rendered
    assert 'qcopilot_test_latency_ms_p50{route="/ready"} 50' in rendered
    assert 'qcopilot_test_latency_ms_p95{route="/ready"} 95' in rendered
