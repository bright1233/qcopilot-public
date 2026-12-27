"""Validate the immutable-image and evidence requirements for a release.

The repository intentionally keeps local Compose/Kubernetes manifests on the
``stage9`` compatibility tag.  That is useful for development, but it must
never be accepted as a production release.  This checker has two modes:

* default: validate that the manifests contain every required deployment and
  report a truthful ``PENDING_EXTERNAL`` result when release inputs are not
  supplied;
* ``--strict``: require all image overrides to be SHA-256 digests and require
  an SBOM plus vulnerability report produced by the release pipeline.

No credentials or image contents are printed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

IMAGE_DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$", re.IGNORECASE)
REQUIRED_DEPLOYMENTS = {
    "qcopilot-backend",
    "qcopilot-frontend",
    "qcopilot-worker",
    "qcopilot-knowledge-worker",
    "qcopilot-report-worker",
    "qcopilot-report-render",
    "qcopilot-mcp-worker",
    "qcopilot-qgis-worker",
    "qcopilot-outbox-dispatcher",
}
REQUIRED_QUEUES = {"gis.default", "knowledge.default", "report.default", "report.render", "mcp.local", "gis.qgis"}
REQUIRED_READINESS_PROBES = len(REQUIRED_DEPLOYMENTS)
RUNTIME_VERSION_KEYS = (
    "QCOPILOT_SOURCE_REVISION",
    "QCOPILOT_CONFIG_REVISION",
    "QCOPILOT_MIGRATION_HEAD",
    "QCOPILOT_IMAGE_DIGEST",
)
REQUIRED_RESOURCES = {
    "ConfigMap": {"qcopilot-runtime", "qcopilot-prometheus-rules"},
    "PersistentVolumeClaim": {"qcopilot-artifacts"},
    "ResourceQuota": {"qcopilot-runtime"},
    "NetworkPolicy": {
        "qcopilot-default-ingress-deny",
        "qcopilot-frontend-ingress",
        "qcopilot-backend-ingress",
    },
    "PodDisruptionBudget": {"qcopilot-backend", "qcopilot-frontend"},
}


def _image_override(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    return value or None


def _image_digest(value: str | None) -> str | None:
    """Return the immutable digest from an image reference, if present."""

    if not value:
        return None
    match = re.search(r"@sha256:([0-9a-f]{64})$", value, re.IGNORECASE)
    return match.group(1).lower() if match else None


def _raw_digest(value: str | None) -> str | None:
    """Return a digest from either ``sha256:<hex>`` or an image reference."""

    if not value:
        return None
    raw = value.strip().lower()
    if re.fullmatch(r"sha256:[0-9a-f]{64}", raw):
        return raw[7:]
    return _image_digest(raw)


def _manifest_image_by_kind(images: list[str]) -> dict[str, str]:
    """Map immutable manifest image references to release evidence names."""

    result: dict[str, str] = {}
    names = {
        "backend": "backend",
        "frontend": "frontend",
        "report": "report",
        "report-worker": "report",
        "qgis": "qgis",
        "qgis-worker": "qgis",
    }
    for image in images:
        reference = image.split("@", 1)[0]
        basename = reference.rsplit("/", 1)[-1]
        for source_name, kind in names.items():
            if basename == source_name and _image_digest(image):
                result.setdefault(kind, image)
    return result


def _evidence_digests(path: str | None, *, kind: str) -> dict[str, str]:
    """Read evidence index entries as ``kind -> digest`` without trusting them.

    Evidence files are release inputs, so malformed or third-party generated JSON
    must make the release gate fail rather than being silently ignored.
    """

    if not path:
        return {}
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    entries = payload.get("images" if kind == "sbom" else "reports", [])
    if not isinstance(entries, list):
        return {}
    result: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name") if kind == "sbom" else None
        if not name and kind != "sbom":
            report = str(entry.get("report", ""))
            name = report.split(".", 1)[0] if report else None
        digest = _image_digest(str(entry.get("image", "")))
        if name and digest:
            result[str(name)] = digest
    return result


def _missing_evidence_artifacts(path: str | None, *, kind: str) -> list[str]:
    """Return referenced SBOM/SARIF files that are absent from the evidence bundle."""

    if not path:
        return []
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entries = payload.get("images" if kind == "sbom" else "reports", [])
    if not isinstance(entries, list):
        return []
    field = "sbom" if kind == "sbom" else "report"
    root = Path(path).parent
    missing: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name") if kind == "sbom" else str(entry.get("report", "")).split(".", 1)[0]
        artifact = entry.get(field)
        if name and artifact and not (root / str(artifact)).is_file():
            missing.append(f"{kind}:{name}")
    return missing


def _evidence_status(path: str | None) -> str | None:
    """Read an optional producer status from an evidence index.

    A blocked scanner is different from a missing file.  Preserve that reason
    in the release result so an operator can fix the required external input
    without inspecting the raw index manually.
    """

    if not path:
        return None
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    status = payload.get("status")
    return str(status) if status else None


def _deployment_names(manifest_text: str) -> set[str]:
    """Return names from actual Deployment documents only.

    A simple repository-wide ``name:`` regex also matches ConfigMaps and
    Secrets (for example ``qcopilot-runtime``), which made the release report
    claim more Deployments than the cluster would receive.  Keep this checker
    dependency-free while still binding the name to the Deployment document.
    """

    names: set[str] = set()
    for document in re.split(r"^---\s*$", manifest_text, flags=re.MULTILINE):
        if not re.search(r"^kind:\s*Deployment\s*$", document, flags=re.MULTILINE):
            continue
        match = re.search(
            r"^metadata:\s*\r?\n\s{2}name:\s*(qcopilot-[a-z0-9-]+)\s*$",
            document,
            flags=re.MULTILINE,
        )
        if match:
            names.add(match.group(1))
    return names


def _resource_names(manifest_text: str, kind: str) -> set[str]:
    """Return metadata names for one Kubernetes resource kind."""

    names: set[str] = set()
    for document in re.split(r"^---\s*$", manifest_text, flags=re.MULTILINE):
        if not re.search(rf"^kind:\s*{re.escape(kind)}\s*$", document, flags=re.MULTILINE):
            continue
        match = re.search(
            r"^metadata:\s*\r?\n\s{2}name:\s*([a-z0-9.-]+)\s*$",
            document,
            flags=re.MULTILINE,
        )
        if match:
            names.add(match.group(1))
    return names


def _runtime_metadata(manifest_text: str) -> tuple[dict[str, str], list[str]]:
    """Read non-secret runtime version fields from the release ConfigMap.

    Production readiness reports these values through ``/ready``.  A release
    that leaves a template marker in the ConfigMap cannot be correlated with
    its source, migration, or image and must fail strict validation.
    """

    values: dict[str, str] = {}
    missing: list[str] = []
    for key in RUNTIME_VERSION_KEYS:
        match = re.search(rf"^\s{{2}}{re.escape(key)}:\s*(.*?)\s*$", manifest_text, flags=re.MULTILINE)
        if not match:
            missing.append(key)
            continue
        value = match.group(1).strip().strip('"').strip("'")
        values[key] = value
        lowered = value.lower()
        if not value or lowered in {"unknown", "unversioned", "runtime-unresolved"} or value.startswith("REPLACE_WITH_"):
            missing.append(key)
        if key == "QCOPILOT_IMAGE_DIGEST" and not re.fullmatch(
            r"sha256:[0-9a-f]{64}", value, flags=re.IGNORECASE
        ):
            missing.append(key)
    return values, sorted(set(missing))


def validate(manifest_root: Path, *, strict: bool) -> dict[str, Any]:
    files = sorted(manifest_root.glob("*.yaml"))
    if not files:
        raise SystemExit(f"manifest directory is empty: {manifest_root}")
    # Insert document separators between files as well as respecting the
    # separators already present inside multi-document manifests.  Without
    # this, the final document of one file can be joined to the first document
    # of the next and resource-kind/name checks become nondeterministic.
    text = "\n---\n".join(path.read_text(encoding="utf-8") for path in files)
    runtime_metadata, missing_runtime_metadata = _runtime_metadata(text)
    deployments = _deployment_names(text)
    queues = set(re.findall(r"--queues=([a-z0-9.]+)", text))
    missing_deployments = sorted(REQUIRED_DEPLOYMENTS - deployments)
    missing_queues = sorted(REQUIRED_QUEUES - queues)
    missing_resources = {
        kind: sorted(names - _resource_names(text, kind))
        for kind, names in REQUIRED_RESOURCES.items()
    }
    readiness_probe_count = len(re.findall(r"^\s+readinessProbe:\s*$", text, re.MULTILINE))
    missing_readiness_probes = max(0, REQUIRED_READINESS_PROBES - readiness_probe_count)
    image_vars = {
        "backend": "QCOPILOT_BACKEND_IMAGE",
        "frontend": "QCOPILOT_FRONTEND_IMAGE",
        "report": "QCOPILOT_REPORT_IMAGE",
        "qgis": "QCOPILOT_QGIS_IMAGE",
    }
    manifest_images = sorted(
        {
            match.group(1)
            for match in re.finditer(
                r"^\s*image:\s*([^\s#]+)", text, flags=re.MULTILINE
            )
        }
    )
    mutable_manifest_images = sorted(
        image for image in manifest_images if "@sha256:" not in image
    )
    manifest_immutable_images = _manifest_image_by_kind(manifest_images)
    runtime_image_digest = _raw_digest(runtime_metadata.get("QCOPILOT_IMAGE_DIGEST"))
    backend_image_digest = _image_digest(manifest_immutable_images.get("backend"))
    runtime_image_digest_mismatch = bool(
        runtime_image_digest
        and backend_image_digest
        and runtime_image_digest != backend_image_digest
    )
    manifest_image_mismatches = sorted(
        kind
        for kind, variable in image_vars.items()
        if _image_override(variable)
        and kind in manifest_immutable_images
        and _image_digest(_image_override(variable))
        != _image_digest(manifest_immutable_images[kind])
    )
    images = {
        kind: _image_override(variable) or manifest_immutable_images.get(kind)
        for kind, variable in image_vars.items()
    }
    missing_images = sorted(kind for kind, value in images.items() if not value)
    non_immutable = sorted(kind for kind, value in images.items() if value and not IMAGE_DIGEST.search(value))
    evidence = {
        "sbom": os.environ.get("QCOPILOT_SBOM_PATH", "").strip() or None,
        "vulnerability_report": os.environ.get("QCOPILOT_VULNERABILITY_REPORT_PATH", "").strip() or None,
    }
    evidence_statuses = {
        name: _evidence_status(path) for name, path in evidence.items() if path
    }
    missing_evidence = sorted(key for key, value in evidence.items() if not value or not Path(value).is_file())
    stale_evidence: list[str] = []
    invalid_evidence: list[str] = []
    if not missing_evidence:
        for evidence_kind, evidence_path in evidence.items():
            evidence_name = "sbom" if evidence_kind == "sbom" else "vulnerability_report"
            evidence_digests = _evidence_digests(evidence_path, kind="sbom" if evidence_kind == "sbom" else "vulnerability")
            if not evidence_digests:
                invalid_evidence.append(evidence_name)
                status = evidence_statuses.get(evidence_name)
                if status:
                    invalid_evidence.append(f"{evidence_name}_status:{status}")
                continue
            invalid_evidence.extend(
                f"{evidence_name}_artifact:{item.split(':', 1)[1]}"
                for item in _missing_evidence_artifacts(
                    evidence_path,
                    kind="sbom" if evidence_kind == "sbom" else "vulnerability",
                )
            )
            for image_kind, image_value in images.items():
                expected_digest = _image_digest(image_value)
                if expected_digest and evidence_digests.get(image_kind) != expected_digest:
                    stale_evidence.append(f"{evidence_name}:{image_kind}")
    result = {
        "manifest_root": str(manifest_root),
        "deployments": sorted(deployments),
        "queues": sorted(queues),
        "missing_deployments": missing_deployments,
        "missing_queues": missing_queues,
        "missing_resources": missing_resources,
        "manifest_images": manifest_images,
        "mutable_manifest_images": mutable_manifest_images,
        "readiness_probe_count": readiness_probe_count,
        "missing_readiness_probes": missing_readiness_probes,
        "runtime_metadata": runtime_metadata,
        "missing_runtime_metadata": missing_runtime_metadata,
        "runtime_image_digest_mismatch": runtime_image_digest_mismatch,
        "image_overrides_configured": sorted(kind for kind, value in images.items() if value),
        "manifest_immutable_images": sorted(manifest_immutable_images),
        "manifest_image_mismatches": manifest_image_mismatches,
        "non_immutable_images": non_immutable,
        "missing_image_overrides": missing_images,
        "missing_evidence": missing_evidence,
        "stale_evidence": sorted(stale_evidence),
        "invalid_evidence": sorted(invalid_evidence),
        "evidence_statuses": evidence_statuses,
        "strict": strict,
    }
    structural_errors = (
        missing_deployments
        or missing_queues
        or missing_readiness_probes
        or any(missing_resources.values())
    )
    release_errors = (
        missing_images
        or non_immutable
        or missing_evidence
        or stale_evidence
        or invalid_evidence
        or mutable_manifest_images
        or manifest_image_mismatches
        or (strict and missing_runtime_metadata)
        or (strict and runtime_image_digest_mismatch)
    )
    if structural_errors or strict and release_errors:
        result["status"] = "FAIL"
    elif release_errors:
        result["status"] = "PENDING_EXTERNAL"
    else:
        result["status"] = "PASS"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest-root", type=Path, default=Path("deploy/k8s"))
    parser.add_argument("--strict", action="store_true", help="fail unless immutable images and evidence are supplied")
    parser.add_argument(
        "--allow-pending-external",
        action="store_true",
        help="return success for a structurally valid manifest awaiting release inputs",
    )
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()
    result = validate(args.manifest_root, strict=args.strict)
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"Release manifest = {result['status']}")
        print(f"Deployments={len(result['deployments'])} Queues={len(result['queues'])}")
        if result["missing_deployments"]:
            print("Missing deployments: " + ", ".join(result["missing_deployments"]))
        if result["missing_queues"]:
            print("Missing queues: " + ", ".join(result["missing_queues"]))
        for resource_kind, missing in result["missing_resources"].items():
            if missing:
                print(f"Missing {resource_kind}: " + ", ".join(missing))
        if result["missing_readiness_probes"]:
            print(
                "Readiness probes pending: "
                f"{result['missing_readiness_probes']} (found {result['readiness_probe_count']})"
            )
        if result["missing_runtime_metadata"]:
            print(
                "Runtime version metadata pending: "
                + ", ".join(result["missing_runtime_metadata"])
            )
        if result["runtime_image_digest_mismatch"]:
            print("Runtime image digest does not match the Backend manifest image")
        if result["missing_image_overrides"]:
            print("Image overrides pending: " + ", ".join(result["missing_image_overrides"]))
        if result["non_immutable_images"]:
            print("Non-immutable image overrides: " + ", ".join(result["non_immutable_images"]))
        if result["mutable_manifest_images"]:
            print(
                "Manifest images are not immutable; render a release overlay: "
                + ", ".join(result["mutable_manifest_images"])
            )
        if result["missing_evidence"]:
            print("Evidence pending: " + ", ".join(result["missing_evidence"]))
        if result["stale_evidence"]:
            print("Evidence does not match image digest: " + ", ".join(result["stale_evidence"]))
        if result["invalid_evidence"]:
            print("Evidence is invalid or unreadable: " + ", ".join(result["invalid_evidence"]))
    if result["status"] == "PASS" or (result["status"] == "PENDING_EXTERNAL" and args.allow_pending_external):
        return 0
    return 2 if result["status"] == "PENDING_EXTERNAL" else 1


if __name__ == "__main__":
    raise SystemExit(main())
