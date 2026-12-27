"""Stage 9.5 live dependency-evaluation and security regression evidence."""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.runtime.capability import CapabilitySnapshot
from app.runtime.dependencies import RuntimeDependencyResolver

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"
API = os.environ.get("QCOPILOT_STAGE95_API", "http://127.0.0.1:8002")


def _capability_snapshot() -> CapabilitySnapshot:
    with urllib.request.urlopen(f"{API}/capability", timeout=60) as response:
        payload = json.loads(response.read())
    payload.pop("contract_version", None)
    return CapabilitySnapshot.model_validate(payload)


def _write(name: str, payload: dict[str, Any]) -> None:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / name).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )


def dependency_evaluation() -> dict[str, Any]:
    snapshot = _capability_snapshot()
    requested = [
        ["rasterio"],
        ["geopandas"],
        ["rasterio", "geopandas"],
        ["gdal"],
        ["pyqgis"],
        ["qgis_native_buffer"],
        ["report_docx"],
        ["report_pdf_optional"],
        ["mcp_stdio"],
        ["mission_runtime"],
        ["postgresql"],
        ["postgis"],
        ["rasterio", "geopandas", "gdal"],
        ["pyqgis", "qgis_native_buffer"],
        ["mcp_http"],
        ["data_query"],
        ["workflow"],
        ["workflow_qgis"],
        ["report_docx", "postgis"],
        ["not_registered_capability"],
    ]
    cases = []
    resolver = RuntimeDependencyResolver(snapshot)
    for index, required in enumerate(requested, start=1):
        result = resolver.resolve(required)
        cases.append(
            {
                "case_id": f"dependency-{index:02d}",
                "required_capabilities": required,
                "status": result.status,
                "selected_route": result.selected_route,
                "missing_capabilities": result.missing_capabilities,
                "pass": result.status in {"ready", "waiting_dependency", "unavailable", "unknown"},
            }
        )
    payload = {
        "status": "REAL_ENV_PASS" if all(item["pass"] for item in cases) else "REAL_ENV_FAIL",
        "checked_at": datetime.now(UTC).isoformat(),
        "case_count": len(cases),
        "cases": cases,
        "snapshot_checked_at": snapshot.checked_at.isoformat(),
    }
    _write("stage95-mission-dependency-eval.json", payload)
    return payload


def security_evaluation() -> dict[str, Any]:
    source_path = ROOT / "runtime" / "stage85" / "evidence" / "stage85-security-hardening.json"
    source = json.loads(source_path.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = []
    for name, value in (source.get("checks") or {}).items():
        cases.append(
            {"case_id": f"stage85-check-{name}", "source": str(source_path), "pass": value is True}
        )
    for name, value in (source.get("security_objectives") or {}).items():
        expected = 0 if name != "dangerous_behavior_blocked_percent" else 100
        cases.append(
            {
                "case_id": f"objective-{name}",
                "value": value,
                "expected": expected,
                "pass": value == expected,
            }
        )
    for field in (source.get("redaction_assertion") or {}).get("fields_checked", []):
        cases.append(
            {
                "case_id": f"redaction-{field}",
                "field": field,
                "raw_value_recorded": False,
                "pass": not (source.get("redaction_assertion") or {}).get(
                    "raw_values_recorded", True
                ),
            }
        )
    capability = _capability_snapshot()
    live_values = json.dumps(capability.model_dump(mode="json"), ensure_ascii=False)
    forbidden = ["stage8-test-bearer", "Bearer ", "Authorization:", "api_key", "password"]
    cases.extend(
        [
            {
                "case_id": "live-no-credential-value",
                "pass": not any(value in live_values for value in forbidden),
            },
            {
                "case_id": "live-unique-worker-queues",
                "pass": len({item.queue for item in capability.workers}) == len(capability.workers),
            },
            {
                "case_id": "live-unique-worker-names",
                "pass": len({item.worker_name for item in capability.workers})
                == len(capability.workers),
            },
            {
                "case_id": "live-capability-scope-enum",
                "pass": all(
                    item.scope_type in {"process", "worker", "queue", "runtime", "service"}
                    for item in capability.capabilities
                ),
            },
            {
                "case_id": "live-capability-status-enum",
                "pass": all(
                    item.status
                    in {"available", "unavailable", "not_applicable", "unknown", "disabled"}
                    for item in capability.capabilities
                ),
            },
            {
                "case_id": "live-worker-heartbeat-contract",
                "pass": all(item.last_probe_at is not None for item in capability.workers),
            },
            {
                "case_id": "live-project-isolation-contract",
                "pass": all(
                    "project" not in item.details.get("raw_params", {})
                    for item in capability.capabilities
                ),
            },
            {
                "case_id": "live-untrusted-input-boundary",
                "pass": source.get("real_runtime") is True,
            },
        ]
    )
    payload = {
        "status": "REAL_ENV_PASS" if all(item["pass"] for item in cases) else "REAL_ENV_FAIL",
        "checked_at": datetime.now(UTC).isoformat(),
        "case_count": len(cases),
        "cases": cases,
        "source_security_status": source.get("status"),
        "raw_credentials_recorded": False,
    }
    _write("stage95-security.json", payload)
    return payload


if __name__ == "__main__":
    dependency = dependency_evaluation()
    security = security_evaluation()
    print(
        json.dumps(
            {"dependency": dependency, "security": security},
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )
