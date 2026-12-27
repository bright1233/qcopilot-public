"""Probe the four runtime queues required by the GIS workbench.

This intentionally does not include the retired ``mission.default`` queue.
It is a small, reproducible Stage 1 check: inspect queue consumers, dispatch
the registered health task, and assert the capability-specific response.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.workflow.celery_app import celery_app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage1" / "evidence"

EXPECTED = {
    "gis.default": {
        "task": "qcopilot.workflow.health",
        "timeout": 60,
        "assert": {"geopandas": True, "rasterio": True},
    },
    "gis.qgis": {
        "task": "qcopilot.workflow.qgis_health",
        "timeout": 120,
        "assert": {"qgis": True, "native_buffer": True, "gdal": True},
    },
    "report.default": {
        "task": "qcopilot.report.health",
        "timeout": 60,
        "assert": {"postgres": True, "docx": True},
    },
    "mcp.local": {
        "task": "qcopilot.mcp.local.health",
        "timeout": 60,
        "assert": {"stdio_enabled": True},
    },
}


def _ready_snapshot(api: str) -> dict[str, Any]:
    try:
        with urllib.request.urlopen(f"{api.rstrip('/')}/ready", timeout=30) as response:
            return json.loads(response.read())
    except (OSError, ValueError, urllib.error.HTTPError) as exc:
        return {"status": "unavailable", "error": type(exc).__name__}


def _probe() -> dict[str, Any]:
    inspect = celery_app.control.inspect(timeout=2)
    pings = inspect.ping() or {}
    active_queues = inspect.active_queues() or {}
    workers: dict[str, Any] = {}
    all_passed = True

    for queue, spec in EXPECTED.items():
        consumers = sorted(
            name
            for name, queues in active_queues.items()
            if any(item.get("name") == queue for item in queues)
        )
        item: dict[str, Any] = {
            "queue": queue,
            "task": spec["task"],
            "consumers": consumers,
            "heartbeat": bool(consumers and all(name in pings for name in consumers)),
        }
        try:
            result = celery_app.send_task(spec["task"], queue=queue)
            value = result.get(timeout=spec["timeout"])
            item["task_id"] = result.id
            item["health"] = value
            item["capabilities_pass"] = all(
                value.get(key) is expected for key, expected in spec["assert"].items()
            )
        except Exception as exc:  # pragma: no cover - exercised by live runtime
            item["error"] = type(exc).__name__
            item["capabilities_pass"] = False
        item["pass"] = bool(item["heartbeat"] and item["capabilities_pass"])
        all_passed = all_passed and item["pass"]
        workers[queue] = item

    return {
        "status": "REAL_ENV_PASS" if all_passed else "REAL_ENV_FAIL",
        "checked_at": datetime.now(UTC).isoformat(),
        "expected_queues": list(EXPECTED),
        "ping_workers": sorted(pings),
        "workers": workers,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--api",
        default=os.environ.get("QCOPILOT_STAGE1_API", "http://127.0.0.1:8002"),
    )
    args = parser.parse_args()
    evidence = _probe()
    evidence["api"] = {"base": args.api, "ready": _ready_snapshot(args.api)}
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    target = EVIDENCE / "stage1-worker-probe.json"
    target.write_text(
        json.dumps(evidence, ensure_ascii=True, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(evidence, ensure_ascii=True, indent=2, default=str))
    if evidence["status"] != "REAL_ENV_PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
