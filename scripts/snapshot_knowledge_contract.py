"""Freeze the knowledge/datasets OpenAPI surface and representative responses."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from app.main import app
from fastapi.testclient import TestClient


def _scrub(value: Any, *, key: str = "") -> Any:
    if isinstance(value, dict):
        return {name: _scrub(item, key=name) for name, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item, key=key) for item in value[:3]]
    if key in {"request_id", "trace_id"}:
        return "<request-id>"
    if key.endswith("_at") or key in {"created_at", "updated_at", "uploaded_at"}:
        return "<timestamp>"
    if isinstance(value, str) and re.fullmatch(r"(?:kb|doc|chunk|run|file|project)[-_a-zA-Z0-9]+", value):
        return "<id>"
    return value


def snapshot(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    openapi = app.openapi()
    paths = {
        path: definition
        for path, definition in openapi.get("paths", {}).items()
        if path.startswith(("/api/v1/knowledge", "/api/v1/datasets"))
    }
    openapi_snapshot = {
        "openapi": openapi.get("openapi"),
        "info": openapi.get("info", {}),
        "paths": paths,
        "components": openapi.get("components", {}),
    }
    (output_dir / "knowledge-openapi.snapshot.json").write_text(
        json.dumps(openapi_snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    client = TestClient(app)
    samples: dict[str, Any] = {}
    for path in (
        "/api/v1/knowledge?project_id=project_001",
        "/api/v1/datasets?project_id=project_001",
        "/api/v1/knowledge/kb_7f8e2b9a/documents",
        "/api/v1/datasets/kb_7f8e2b9a/documents",
    ):
        response = client.get(path)
        response.raise_for_status()
        samples[path] = _scrub(response.json())
    (output_dir / "knowledge-response-samples.json").write_text(
        json.dumps(samples, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, default=Path("docs/contracts"))
    args = parser.parse_args()
    snapshot(args.output_dir)
    print(f"knowledge_contract_snapshot={args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
