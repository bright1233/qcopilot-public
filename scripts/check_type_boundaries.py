"""Run the reproducible type boundary gate for optional/runtime-sensitive modules.

The full application still contains legacy mixins and optional third-party
packages without published stubs.  This gate keeps the security and runtime
boundaries that were changed in the current release independently checkable.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
TARGETS = [
    "app/algorithm/providers/registry.py",
    "app/core/config.py",
    "app/core/rate_limit.py",
    "app/core/security.py",
    "app/operator_skills/registry.py",
    "app/tools/registry.py",
    "app/workflow/adapters.py",
    "app/workflow/contracts.py",
    "app/workflow/qgis_tasks.py",
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, help="Write a JSON evidence file")
    args = parser.parse_args()

    command = [
        sys.executable,
        "-m",
        "mypy",
        *TARGETS,
        "--follow-imports=skip",
        "--no-error-summary",
        "--show-error-codes",
    ]
    completed = subprocess.run(
        command,
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=False,
    )
    evidence = {
        "generated_at": datetime.now(UTC).isoformat(),
        "status": "PASS" if completed.returncode == 0 else "FAIL",
        "scope": "changed runtime/security type boundaries",
        "targets": TARGETS,
        "command": command,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
        "returncode": completed.returncode,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
