"""Produce a reproducible P50/P95 latency baseline from persisted traces.

The report intentionally reads only aggregate telemetry.  It never prints
prompts, responses, credentials, project identifiers, or connection strings.
It is used by the local performance gate before changing retrieval or agent
concurrency.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_ROOT_CANDIDATE = Path(__file__).resolve().parents[1]
if (_ROOT_CANDIDATE / "run_windows.py").is_file():
    BACKEND_ROOT = _ROOT_CANDIDATE
    ROOT = BACKEND_ROOT.parent
else:
    ROOT = _ROOT_CANDIDATE
    BACKEND_ROOT = ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from run_windows import load_env_file


def _rows(connection: Any, statement: str) -> list[dict[str, Any]]:
    from sqlalchemy import text

    return [dict(row) for row in connection.execute(text(statement)).mappings().all()]


def collect(env_file: str) -> dict[str, Any]:
    load_env_file(env_file)
    from app.core.config import get_settings
    from app.db.session import build_engine

    settings = get_settings(env_file)
    engine = build_engine(settings.database_url)
    with engine.connect() as connection:
        llm_by_role = _rows(
            connection,
            """
            SELECT role, provider, count(*)::int AS calls,
                   round(avg(latency_ms)::numeric, 2)::float AS avg_latency_ms,
                   round(percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms)::numeric, 2)::float AS p50_latency_ms,
                   round(percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)::numeric, 2)::float AS p95_latency_ms,
                   coalesce(sum(total_token_count), 0)::int AS total_tokens,
                   coalesce(sum(retry_count), 0)::int AS retries,
                   count(*) FILTER (WHERE status <> 'completed')::int AS non_completed
            FROM llm_call_logs
            WHERE latency_ms IS NOT NULL
            GROUP BY role, provider
            ORDER BY role, provider
            """,
        )
        traces_by_agent = _rows(
            connection,
            """
            SELECT agent_name, event_type, count(*)::int AS events,
                   round(percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms)::numeric, 2)::float AS p50_latency_ms,
                   round(percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)::numeric, 2)::float AS p95_latency_ms
            FROM agent_traces
            WHERE latency_ms IS NOT NULL
            GROUP BY agent_name, event_type
            ORDER BY agent_name, event_type
            """,
        )

    return {
        "status": "BASELINE_CAPTURED",
        "captured_at": datetime.now(UTC).isoformat(),
        "profile": settings.runtime_profile,
        "database": "configured_database",
        "llm_by_role": llm_by_role,
        "agent_traces_by_agent": traces_by_agent,
        "notes": [
            "Aggregates exclude rows without latency_ms.",
            "No prompt, response, project identifier, or credential is included.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "runtime" / "performance" / "baseline.json",
    )
    args = parser.parse_args()
    payload = collect(args.env_file)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": payload["status"], "output": str(args.output), "llm_groups": len(payload["llm_by_role"]), "trace_groups": len(payload["agent_traces_by_agent"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
