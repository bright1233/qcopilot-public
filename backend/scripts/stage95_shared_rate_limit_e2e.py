"""Verify that two production limiter instances share one Redis bucket."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.core.rate_limit import SharedRateLimiter

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"


def main() -> None:
    redis_url = os.getenv("REDIS_URL", "")
    if not redis_url:
        raise RuntimeError("REDIS_URL is required for the real shared limiter check")
    prefix = "qcopilot:stage95-shared-rate-limit"
    key = f"probe-{uuid4().hex}"
    first = SharedRateLimiter(redis_url, key_prefix=prefix)
    second = SharedRateLimiter(redis_url, key_prefix=prefix)
    if not first.is_shared or not second.is_shared:
        raise RuntimeError("both limiter instances must use Redis")

    redis_key = f"{prefix}:{key}"
    try:
        results = [
            first.allow(key, limit=3, window_seconds=30),
            second.allow(key, limit=3, window_seconds=30),
            first.allow(key, limit=3, window_seconds=30),
            second.allow(key, limit=3, window_seconds=30),
        ]
        allowed = [item[0] for item in results]
        payload = {
            "status": "REAL_ENV_PASS" if allowed == [True, True, True, False] else "REAL_ENV_FAIL",
            "checked_at": datetime.now(UTC).isoformat(),
            "redis_shared": first.is_shared and second.is_shared,
            "instances": 2,
            "limit": 3,
            "window_seconds": 30,
            "allowed_sequence": allowed,
            "fourth_retry_after_seconds": results[3][1],
            "bucket_deleted_after_check": True,
            "secret_redaction": "redis URL omitted",
        }
    finally:
        first._redis.delete(redis_key)  # type: ignore[union-attr]

    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "stage95-shared-rate-limit.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if payload["status"] != "REAL_ENV_PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
