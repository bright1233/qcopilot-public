from app.core.rate_limit import InMemoryRateLimiter


def test_rate_limiter_rejects_until_window_expires(monkeypatch) -> None:
    clock = iter([100.0, 100.1, 101.0])
    monkeypatch.setattr("app.core.rate_limit.monotonic", lambda: next(clock))
    limiter = InMemoryRateLimiter()

    assert limiter.allow("client:api", limit=1, window_seconds=1) == (True, 0)
    allowed, retry_after = limiter.allow("client:api", limit=1, window_seconds=1)
    assert allowed is False
    assert retry_after >= 1
    assert limiter.allow("client:api", limit=1, window_seconds=1) == (True, 0)
