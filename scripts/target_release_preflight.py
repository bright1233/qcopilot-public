"""Generate a secret-safe P2-P6 target-environment preflight report.

The local repository can validate configuration shape, but it cannot claim
that a target cluster, database, registry, shared storage, or backup system is
reachable.  This command records those facts explicitly so a release review
gets a reproducible ``READY`` or ``BLOCKED_EXTERNAL`` result instead of a
handwritten status update.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REQUIRED_EXTERNAL_INPUTS = {
    "Kubernetes": ["KUBECONFIG"],
    "database": ["DATABASE_URL", "STAGE4_DATABASE_URL", "STAGE4_QUERY_ROLE"],
    "broker": ["CELERY_BROKER_URL"],
    "shared_cache": ["REDIS_URL"],
    "capability_token": ["QCOPILOT_CAPABILITY_TOKEN"],
    "artifact_storage": [
        "QCOPILOT_ARTIFACT_ROOT",
        "QCOPILOT_DATA_ASSET_ROOT",
        "QCOPILOT_KNOWLEDGE_STORAGE_ROOT",
    ],
    "release_evidence": [
        "QCOPILOT_SBOM_PATH",
        "QCOPILOT_VULNERABILITY_REPORT_PATH",
    ],
}

REQUIRED_MONITORING_ALERTS = {
    "QCopilotApiErrorRateHigh",
    "QCopilotApiLatencyHigh",
    "QCopilotRateLimiterUnavailable",
    "QCopilotCeleryFailureRateHigh",
    "QCopilotOutboxRetrying",
    "QCopilotQueueBacklogHigh",
}
DEFAULT_OUTPUT = Path("runtime") / "target-release-preflight.json"
_PLACEHOLDER_VALUE = re.compile(
    r"^(?:REPLACE_WITH(?:_|$)|change-me(?:-|$)|<[^>]+>|TODO(?:_|$))",
    re.IGNORECASE,
)
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _configured(name: str) -> bool:
    value = os.environ.get(name, "").strip()
    return bool(value) and _PLACEHOLDER_VALUE.match(value) is None


def _load_env_file(path: Path | None) -> dict[str, Any]:
    """Load a simple ``KEY=VALUE`` file without printing its values.

    Values already supplied by the process take precedence.  The parser is
    deliberately small and does not expand variables or execute shell syntax,
    so a target Secret reference can be checked without evaluating arbitrary
    content from a deployment file.
    """

    if path is None:
        return {"provided": False, "loaded": False, "invalid_lines": []}
    path = Path(path)
    if not path.is_file():
        return {
            "provided": True,
            "loaded": False,
            "path": str(path),
            "invalid_lines": [],
            "missing": True,
        }
    invalid_lines: list[int] = []
    loaded = 0
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {
            "provided": True,
            "loaded": False,
            "path": str(path),
            "invalid_lines": [],
            "unreadable": True,
        }
    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        # Windows editors may write a UTF-8 BOM.  Treat it as file metadata,
        # not part of the first variable name, so a valid target env file does
        # not become an unexplained missing-input report.
        if line_number == 1:
            line = line.lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            invalid_lines.append(line_number)
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if _ENV_NAME.fullmatch(name) is None:
            invalid_lines.append(line_number)
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if not os.environ.get(name, "").strip():
            os.environ[name] = value
        loaded += 1
    return {
        "provided": True,
        "loaded": True,
        "path": str(path),
        "loaded_entries": loaded,
        "invalid_lines": invalid_lines,
    }


def _kubectl_probe() -> dict[str, Any]:
    executable = shutil.which("kubectl")
    if not executable:
        return {"configured": False, "reachable": False, "reason": "kubectl is not installed"}
    try:
        result = subprocess.run(
            [executable, "config", "current-context"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"configured": True, "reachable": False, "reason": type(exc).__name__}
    context = result.stdout.strip()
    if result.returncode != 0 or not context:
        return {
            "configured": True,
            "reachable": False,
            "reason": "kubectl has no current-context",
        }
    nodes = subprocess.run(
        [executable, "get", "nodes", "--no-headers"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    return {
        "configured": True,
        "reachable": nodes.returncode == 0,
        "context_present": True,
        "context": context,
        "nodes_command_ok": nodes.returncode == 0,
        "reason": None if nodes.returncode == 0 else "kubectl get nodes failed",
    }


def _input_checks() -> dict[str, Any]:
    result: dict[str, Any] = {}
    for group, names in REQUIRED_EXTERNAL_INPUTS.items():
        missing = [name for name in names if not _configured(name)]
        result[group] = {
            "configured": not missing,
            "missing": missing,
        }
    return result


def _monitoring_probe(manifest_root: Path) -> dict[str, Any]:
    """Check that the repository ships an explicit, wired monitoring contract."""

    monitoring_path = manifest_root / "monitoring.yaml"
    kustomization_path = manifest_root / "kustomization.yaml"
    try:
        monitoring = monitoring_path.read_text(encoding="utf-8")
        kustomization = kustomization_path.read_text(encoding="utf-8")
    except OSError as exc:
        return {
            "configured": False,
            "missing": sorted(REQUIRED_MONITORING_ALERTS),
            "reason": type(exc).__name__,
        }
    found = {
        name
        for name in REQUIRED_MONITORING_ALERTS
        if f"alert: {name}" in monitoring
    }
    missing = sorted(REQUIRED_MONITORING_ALERTS - found)
    alert_metadata: dict[str, dict[str, str]] = {}
    alert_matches = list(
        re.finditer(r"(?m)^\s*-\s+alert:\s*([A-Za-z0-9_]+)\s*$", monitoring)
    )
    for index, match in enumerate(alert_matches):
        block_end = (
            alert_matches[index + 1].start()
            if index + 1 < len(alert_matches)
            else len(monitoring)
        )
        block = monitoring[match.start() : block_end]
        metadata: dict[str, str] = {}
        for key in ("owner", "response_window"):
            value = re.search(
                rf"(?m)^\s+{key}:\s*[\"']?([^\"'\s#]+)",
                block,
            )
            if value:
                metadata[key] = value.group(1)
        alert_metadata[match.group(1)] = metadata
    for name in sorted(REQUIRED_MONITORING_ALERTS & found):
        metadata = alert_metadata.get(name, {})
        for key in ("owner", "response_window"):
            if not metadata.get(key):
                missing.append(f"metadata:{name}:{key}")
    wired = "- monitoring.yaml" in kustomization
    if not wired:
        missing.append("kustomize:monitoring.yaml")
    return {
        "configured": not missing,
        "missing": missing,
        "alerts": sorted(found),
        "alert_metadata": {
            name: alert_metadata.get(name, {}) for name in sorted(REQUIRED_MONITORING_ALERTS)
        },
        "kustomize_wired": wired,
        "target_prometheus_connected": False,
        "note": (
            "Static rule presence is verified locally; target Prometheus loading "
            "remains an external acceptance step."
        ),
    }


def build_report(manifest_root: Path, *, env_file: Path | None = None) -> dict[str, Any]:
    # Support both ``python scripts/target_release_preflight.py`` and imports
    # such as ``scripts.target_release_preflight.build_report``.  The former
    # puts the scripts directory on sys.path; the latter does not.
    try:
        from .validate_release_manifest import validate
    except ImportError:
        from validate_release_manifest import validate

    env_file_status = _load_env_file(env_file)
    input_checks = _input_checks()
    kubernetes = _kubectl_probe()
    monitoring = _monitoring_probe(manifest_root)
    manifest = validate(manifest_root, strict=True)
    blockers: list[dict[str, str]] = []
    if env_file_status.get("missing") or env_file_status.get("unreadable"):
        blockers.append(
            {
                "stage": "G0",
                "reason": "target preflight env file is missing or unreadable",
            }
        )
    if env_file_status.get("invalid_lines"):
        blockers.append(
            {
                "stage": "G0",
                "reason": "target preflight env file contains invalid lines",
            }
        )
    if not kubernetes.get("reachable"):
        blockers.append({"stage": "P2", "reason": kubernetes["reason"]})
    for group, item in input_checks.items():
        if not item["configured"]:
            blockers.append(
                {
                    "stage": "P2/P3/P4/P5",
                    "reason": f"missing external input group: {group}",
                }
            )
    if manifest["status"] != "PASS":
        blockers.append(
            {
                "stage": "P1/G0",
                "reason": (
                    "release manifest is not strict-pass; "
                    "digest/SBOM/vulnerability evidence is incomplete"
                ),
            }
        )
    if not monitoring.get("configured"):
        blockers.append(
            {
                "stage": "P6",
                "reason": "monitoring rules are missing or not wired into Kustomize",
            }
        )
    return {
        "status": "READY_FOR_TARGET" if not blockers else "BLOCKED_EXTERNAL",
        "checked_at": datetime.now(UTC).isoformat(),
        "env_file": env_file_status,
        "manifest": manifest,
        "kubernetes": kubernetes,
        "input_checks": input_checks,
        "monitoring": monitoring,
        "blockers": blockers,
        "secret_safe": True,
    }


def write_phase_preflight_evidence(report: dict[str, Any], output_dir: Path) -> list[str]:
    """Write truthful precondition records for the P2-P6 evidence slots.

    These files deliberately say ``BLOCKED_EXTERNAL`` or
    ``PRECONDITION_READY``.  They are not substitutes for server-side dry-run,
    migration, business acceptance, or fault-injection evidence.
    """

    checked_at = str(report["checked_at"])
    evidence_names = {
        "p2-k8s-dry-run": "P2",
        "p2-dependency-health": "P2",
        "p2-queue-health": "P2",
        "p3-migration": "P3",
        "p3-data-quality": "P3",
        "p3-vector-rebuild": "P3",
        "p3-restore-check": "P3",
        "p4-business-acceptance": "P4",
        "p5-recovery-preflight": "P5",
        "p6-monitoring-preflight": "P6",
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for stem, phase in evidence_names.items():
        phase_blockers = [
            item for item in report["blockers"] if phase in str(item.get("stage", ""))
        ]
        payload = {
            "phase": phase,
            "evidence_type": "target_preflight",
            "status": "BLOCKED_EXTERNAL" if phase_blockers else "PRECONDITION_READY",
            "checked_at": checked_at,
            "source": "target_release_preflight.py",
            "blockers": phase_blockers,
            "next_step": (
                "Run the phase acceptance procedure in the target environment; "
                "this preflight does not claim phase completion."
            ),
            "secret_safe": True,
        }
        if phase == "P6":
            payload["monitoring"] = report.get("monitoring", {})
        path = output_dir / f"{stem}-{checked_at[:10].replace('-', '')}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        written.append(str(path))
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest-root", type=Path, default=Path("deploy/k8s"))
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        help="load target preflight inputs from a KEY=VALUE file; existing process variables win",
    )
    parser.add_argument(
        "--write-phase-evidence",
        action="store_true",
        help="write P2-P6 precondition records without claiming acceptance",
    )
    args = parser.parse_args()
    report = build_report(args.manifest_root, env_file=args.env_file)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.write_phase_evidence:
        report["phase_preflight_evidence"] = write_phase_preflight_evidence(
            report, args.output.parent
        )
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "READY_FOR_TARGET" else 2


if __name__ == "__main__":
    raise SystemExit(main())
