"""Request limiters used by the API middleware.

Development keeps the dependency-free in-memory limiter. Production uses a
Redis atomic counter so the same bucket is shared by all API replicas. If
Redis is unavailable, protected requests fail closed until the shared limiter
is healthy again.
"""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Callable
from threading import Lock
from time import monotonic
from typing import Any

logger = logging.getLogger(__name__)


class RateLimiterUnavailable(RuntimeError):
    """Raised when production cannot enforce a shared rate limit."""


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = {}
        self._lock = Lock()

    def allow(self, key: str, *, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Return whether a request is allowed and the retry delay in seconds."""

        if limit <= 0 or window_seconds <= 0:
            return True, 0
        now = monotonic()
        cutoff = now - window_seconds
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                retry_after = max(1, int(hits[0] + window_seconds - now))
                return False, retry_after
            hits.append(now)
            if len(self._hits) > 2048:
                self._hits = {
                    item_key: item_hits
                    for item_key, item_hits in self._hits.items()
                    if item_hits and item_hits[-1] > cutoff
                }
            return True, 0


class SharedRateLimiter:
    """Redis-backed fixed-window limiter that fails closed in production."""

    _SCRIPT = """
    local count = redis.call('INCR', KEYS[1])
    if count == 1 then
        redis.call('PEXPIRE', KEYS[1], ARGV[1])
    end
    local ttl = redis.call('PTTL', KEYS[1])
    if count <= tonumber(ARGV[2]) then
        return {1, ttl}
    end
    return {0, ttl}
    """

    def __init__(self, redis_url: str, *, key_prefix: str = "qcopilot:rate-limit") -> None:
        self._key_prefix = key_prefix
        self._redis: Any = None
        self._script: Callable[..., Any] | None = None
        try:
            from redis import Redis

            client = Redis.from_url(
                redis_url,
                socket_connect_timeout=0.25,
                socket_timeout=0.25,
                health_check_interval=30,
                decode_responses=False,
            )
            client.ping()
            self._redis = client
            self._script = client.register_script(self._SCRIPT)
        except Exception:
            logger.exception("Redis rate limiter initialization failed")

    @property
    def is_shared(self) -> bool:
        return self._redis is not None and self._script is not None

    def allow(self, key: str, *, limit: int, window_seconds: int) -> tuple[bool, int]:
        """Return whether a request is allowed and the retry delay in seconds."""

        if limit <= 0 or window_seconds <= 0:
            return True, 0
        script = self._script
        if self._redis is None or script is None:
            raise RateLimiterUnavailable("shared Redis rate limiter is unavailable")
        redis_key = f"{self._key_prefix}:{key}"
        try:
            result = script(
                keys=[redis_key], args=[window_seconds * 1000, limit]
            )
            allowed = bool(int(result[0]))
            ttl_ms = max(1, int(result[1]))
            return allowed, max(1, (ttl_ms + 999) // 1000) if not allowed else 0
        except Exception as exc:
            self._redis = None
            self._script = None
            logger.warning(
                "Redis rate limiter unavailable; protected request rejected", exc_info=True
            )
            raise RateLimiterUnavailable("shared Redis rate limiter is unavailable") from exc


def build_rate_limiter(
    redis_url: str, *, production: bool
) -> InMemoryRateLimiter | SharedRateLimiter:
    """Build a shared limiter only for production profiles."""

    if production:
        return SharedRateLimiter(redis_url)
    return InMemoryRateLimiter()
