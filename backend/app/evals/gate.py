"""CI gate for the follow-up memory and query-strategy evaluations."""

from __future__ import annotations

import json
import sys
from typing import Any

from app.evals.runner import run_memory_dataset_eval, run_query_strategy_eval


def run_follow_up_gates() -> dict[str, Any]:
    """Run deterministic release gates and return their auditable results."""

    memory = run_memory_dataset_eval()
    query_strategy = run_query_strategy_eval()
    return {
        "evaluation_type": "follow_up_release_gates",
        "memory": memory,
        "query_strategy": query_strategy,
        "status": (
            "PASS"
            if memory.get("status") == "PASS" and query_strategy.get("status") == "PASS"
            else "FAIL"
        ),
    }


def main() -> int:
    result = run_follow_up_gates()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
