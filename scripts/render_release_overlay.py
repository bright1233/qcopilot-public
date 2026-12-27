"""Create an immutable Kubernetes release overlay from four image digests.

The repository keeps ``deploy/k8s`` on local ``stage9`` compatibility tags.
This script copies that tree into a release-only directory, replaces every
worker image reference with an explicit digest, and validates the copied
manifests before they are handed to a deployment pipeline.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from collections.abc import Mapping
from pathlib import Path

IMAGE_DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$", re.IGNORECASE)
IMAGE_SOURCES = {
    "backend": "qcopilot/backend:stage9",
    "frontend": "qcopilot/frontend:stage9",
    "report": "qcopilot/report-worker:stage9",
    "qgis": "qcopilot/qgis-worker:stage9",
}
RUNTIME_VERSION_KEYS = {
    "source_revision": "QCOPILOT_SOURCE_REVISION",
    "config_revision": "QCOPILOT_CONFIG_REVISION",
    "migration_head": "QCOPILOT_MIGRATION_HEAD",
    "image_digest": "QCOPILOT_IMAGE_DIGEST",
}


def _image_digest(value: str) -> str:
    """Return the ``sha256:<digest>`` portion of an immutable image reference."""

    match = re.search(r"(@sha256:[0-9a-f]{64})$", value, flags=re.IGNORECASE)
    if not match:
        raise ValueError(f"image reference has no immutable digest: {value}")
    return match.group(1)[1:].lower()


def _runtime_metadata(images: Mapping[str, str], values: Mapping[str, str] | None) -> dict[str, str]:
    """Resolve non-secret runtime version metadata for the ConfigMap.

    Release rendering is allowed to run locally, so absent values remain an
    explicit ``REPLACE_WITH_*`` marker.  Strict release validation then fails
    until the pipeline supplies real values instead of silently deploying
    ``unknown`` runtime diagnostics.
    """

    supplied = values or {}
    defaults = {
        "source_revision": "REPLACE_WITH_SOURCE_REVISION",
        "config_revision": "REPLACE_WITH_CONFIG_REVISION",
        "migration_head": "REPLACE_WITH_MIGRATION_HEAD",
        # The backend digest is the runtime identity used by the API/worker
        # image.  It is derived from the already validated immutable image.
        "image_digest": _image_digest(images["backend"]),
    }
    metadata: dict[str, str] = {}
    for field, key in RUNTIME_VERSION_KEYS.items():
        value = str(supplied.get(field) or os.environ.get(key) or defaults[field]).strip()
        if not value or "\n" in value or "\r" in value:
            raise ValueError(f"runtime metadata {key} must be a single non-empty line")
        if field == "image_digest" and value.lower() != defaults[field].lower():
            raise ValueError(
                "runtime metadata QCOPILOT_IMAGE_DIGEST must match the Backend image digest"
            )
        metadata[field] = value
    return metadata


def _inject_runtime_metadata(configmap: Path, metadata: Mapping[str, str]) -> None:
    """Write version metadata into the copied ``qcopilot-runtime`` ConfigMap."""

    text = configmap.read_text(encoding="utf-8")
    if not re.search(r"^kind:\s*ConfigMap\s*$", text, flags=re.MULTILINE):
        raise ValueError(f"runtime metadata target is not a ConfigMap: {configmap}")
    for field, key in RUNTIME_VERSION_KEYS.items():
        value = json.dumps(metadata[field], ensure_ascii=False)
        pattern = rf"(?m)^(\s{{2}}{re.escape(key)}:\s*).*$"
        text, count = re.subn(pattern, rf"\g<1>{value}", text)
        if count != 1:
            raise ValueError(f"ConfigMap must contain exactly one {key} entry")
    configmap.write_text(text, encoding="utf-8", newline="\n")


def _validate_image(name: str, value: str) -> str:
    image = value.strip()
    if not IMAGE_DIGEST.search(image):
        raise ValueError(f"{name} image must end with @sha256:<64 hex characters>")
    return image


def render_overlay(
    source_root: Path,
    output_root: Path,
    images: Mapping[str, str],
    *,
    force: bool = False,
    runtime_metadata: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Copy and rewrite manifests, returning a validation-ready summary."""

    source = source_root.resolve()
    output = output_root.resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"manifest source does not exist: {source}")
    if output == source:
        raise ValueError("release output must be different from the source manifest directory")
    if source.is_relative_to(output):
        raise ValueError("release output cannot be a parent of the source manifest directory")
    if output.exists():
        if not force:
            raise FileExistsError(f"release output already exists: {output}; use --force to replace it")
        shutil.rmtree(output)

    normalized = {
        kind: _validate_image(kind, images[kind])
        for kind in IMAGE_SOURCES
    }
    metadata = _runtime_metadata(normalized, runtime_metadata)
    shutil.copytree(source, output)
    replacements: dict[str, int] = {}
    for path in sorted(output.glob("*.yaml")):
        text = path.read_text(encoding="utf-8")
        updated = text
        for kind, source_image in IMAGE_SOURCES.items():
            updated, count = re.subn(
                rf"(?m)(^\s*image:\s*){re.escape(source_image)}\s*$",
                rf"\g<1>{normalized[kind]}",
                updated,
            )
            replacements[kind] = replacements.get(kind, 0) + count
        path.write_text(updated, encoding="utf-8", newline="\n")

    _inject_runtime_metadata(output / "configmap.yaml", metadata)

    missing = sorted(kind for kind, count in replacements.items() if count == 0)
    if missing:
        raise ValueError("no source image references were replaced for: " + ", ".join(missing))

    rendered = "\n---\n".join(
        path.read_text(encoding="utf-8") for path in sorted(output.glob("*.yaml"))
    )
    mutable = sorted(
        set(re.findall(r"^\s*image:\s*([^\s#]+)", rendered, flags=re.MULTILINE))
        - set(normalized.values())
    )
    if mutable:
        raise ValueError("mutable image references remain: " + ", ".join(mutable))
    summary = {
        "source": str(source),
        "output": str(output),
        "images": normalized,
        "replacements": replacements,
        "mutable_images": mutable,
        "runtime_metadata": metadata,
        "validation_next_step": "Run validate_release_manifest.py --manifest-root <output> --strict after SBOM and vulnerability evidence are available.",
    }
    (output / "release-overlay.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("deploy/k8s"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--backend-image", required=True)
    parser.add_argument("--frontend-image", required=True)
    parser.add_argument("--report-image", required=True)
    parser.add_argument("--qgis-image", required=True)
    parser.add_argument("--source-revision", default=None)
    parser.add_argument("--config-revision", default=None)
    parser.add_argument("--migration-head", default=None)
    parser.add_argument("--image-digest", default=None)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    summary = render_overlay(
        args.source,
        args.output,
        {
            "backend": args.backend_image,
            "frontend": args.frontend_image,
            "report": args.report_image,
            "qgis": args.qgis_image,
        },
        force=args.force,
        runtime_metadata={
            "source_revision": args.source_revision,
            "config_revision": args.config_revision,
            "migration_head": args.migration_head,
            "image_digest": args.image_digest,
        },
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
