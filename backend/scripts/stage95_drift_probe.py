"""Trigger and recover one real Worker capability drift transition."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stage95_failure_recovery import (  # noqa: E402
    EVIDENCE,
    WORKERS,
    _ready,
    _start_worker,
    _stop_worker,
    _worker_ready,
)


def main() -> None:
    spec = WORKERS["gis.default"]
    stopped = _stop_worker(spec)
    time.sleep(5)
    down = _ready()
    launcher = _start_worker(spec)
    restored = _worker_ready(spec)
    time.sleep(2)
    up = _ready()
    payload = {
        "status": "REAL_ENV_PASS"
        if down.get("runtimes", {}).get("workflow", {}).get("status") == "unavailable"
        and restored
        and up.get("runtimes", {}).get("workflow", {}).get("status") == "ready"
        else "REAL_ENV_FAIL",
        "stopped_pids": stopped,
        "restart_launcher_pid": launcher,
        "worker_restored": restored,
        "during_failure": {
            "runtime": down.get("runtimes", {}).get("workflow"),
            "drift_events": down.get("capability_drift_events", []),
        },
        "after_recovery": {
            "runtime": up.get("runtimes", {}).get("workflow"),
            "drift_events": up.get("capability_drift_events", []),
        },
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "stage95-capability-drift.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
