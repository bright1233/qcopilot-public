"""Kubernetes exec probe for a Celery worker queue."""

from __future__ import annotations

import argparse
from typing import Any

from app.platform.jobs.celery_app import celery_app


def queue_ready(queue: str, *, app: Any = celery_app) -> bool:
    inspector = app.control.inspect(timeout=1)
    workers = inspector.ping() or {}
    queues = inspector.active_queues() or {}
    if not workers:
        return False
    return any(
        queue in {str(item.get("name")) for item in values if item.get("name")}
        for values in queues.values()
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queue", required=True)
    args = parser.parse_args()
    try:
        return 0 if queue_ready(args.queue) else 1
    except Exception:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["queue_ready"]
