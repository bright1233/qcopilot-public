"""Validate the static frontend performance budget after a production build.

The check is deterministic and dependency-free so it can run in CI directly
after ``npm run build``. It protects the workspace shell from accidentally
pulling Cesium back into the entry chunk or growing a single JavaScript asset
without an explicit budget change.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

CESIUM_CHUNK = re.compile(r"^CesiumViewer-[^/]+\.js$")
ENTRY_CHUNK = re.compile(r"^index-[^/]+\.js$")
TIPTAP_CHUNK = re.compile(r"^vendor-tiptap-[^/]+\.js$")


def validate(dist: Path, *, max_entry_bytes: int, max_asset_bytes: int) -> dict[str, object]:
    assets = dist / "assets"
    if not assets.is_dir():
        return {"status": "FAIL", "reason": f"missing build assets directory: {assets}"}

    js_files = sorted(assets.glob("*.js"))
    entry_files = [path for path in js_files if ENTRY_CHUNK.match(path.name)]
    cesium_files = [path for path in js_files if CESIUM_CHUNK.match(path.name)]
    tiptap_files = [path for path in js_files if TIPTAP_CHUNK.match(path.name)]
    oversized = [
        {"file": path.name, "bytes": path.stat().st_size}
        for path in js_files
        if path.stat().st_size > max_asset_bytes
    ]
    entry_bytes = max((path.stat().st_size for path in entry_files), default=0)
    entry_cesium_refs = []
    entry_tiptap_refs = []
    for path in entry_files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "CesiumViewer" in text or "cesium" in text.lower():
            entry_cesium_refs.append(path.name)
        if "@tiptap" in text.lower() or "tiptap" in text.lower():
            entry_tiptap_refs.append(path.name)

    failures: list[str] = []
    if not entry_files:
        failures.append("no Vite entry chunk matching index-*.js")
    if entry_bytes > max_entry_bytes:
        failures.append(f"entry chunk is {entry_bytes} bytes (budget {max_entry_bytes})")
    if oversized:
        failures.append(f"{len(oversized)} JavaScript asset(s) exceed the per-asset budget")
    if not cesium_files:
        failures.append("missing async CesiumViewer chunk")
    if entry_cesium_refs:
        failures.append("Cesium reference found in the entry chunk")
    if not tiptap_files:
        failures.append("missing vendor-tiptap chunk")
    if entry_tiptap_refs:
        failures.append("Tiptap reference found in the entry chunk")

    return {
        "status": "PASS" if not failures else "FAIL",
        "dist": str(dist),
        "entry_bytes": entry_bytes,
        "entry_budget_bytes": max_entry_bytes,
        "per_asset_budget_bytes": max_asset_bytes,
        "javascript_asset_count": len(js_files),
        "cesium_chunks": [path.name for path in cesium_files],
        "tiptap_chunks": [path.name for path in tiptap_files],
        "oversized_assets": oversized,
        "entry_cesium_refs": entry_cesium_refs,
        "entry_tiptap_refs": entry_tiptap_refs,
        "failures": failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=Path("dist"))
    parser.add_argument("--max-entry-bytes", type=int, default=500_000)
    parser.add_argument("--max-asset-bytes", type=int, default=1_200_000)
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()
    result = validate(
        args.dist,
        max_entry_bytes=args.max_entry_bytes,
        max_asset_bytes=args.max_asset_bytes,
    )
    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"Frontend performance budget = {result['status']} "
            f"(entry={result.get('entry_bytes', 0)} bytes, "
            f"assets={result.get('javascript_asset_count', 0)})"
        )
        for failure in result.get("failures", []):
            print(f"- {failure}")
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
