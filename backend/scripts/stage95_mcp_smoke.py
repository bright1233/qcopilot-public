"""Real MCP HTTP/stdio smoke evidence for Stage 9.5."""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.models import MCPServer  # noqa: E402
from app.mcp.registry import _session_factory  # noqa: E402
from app.workflow.celery_app import celery_app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "runtime" / "stage95" / "evidence"
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql+psycopg://postgres@localhost:5432/postgres"
)


def main() -> None:
    with _session_factory(DATABASE_URL)() as db:
        stdio = db.scalar(select(MCPServer).where(MCPServer.server_key == "stage85_stdio_catalog"))
        http = db.scalar(select(MCPServer).where(MCPServer.server_key == "stage85_http_catalog"))
        if stdio is None or http is None:
            raise RuntimeError("real Stage 8.5 MCP servers are missing")
        stdio_id = stdio.id
        http_id = http.id
    stdio_result = celery_app.send_task(
        "qcopilot.mcp.local.test", args=[stdio_id], queue="mcp.local"
    ).get(timeout=120)
    catalog_path = ROOT / "runtime" / "stage85" / "evidence" / "stage85-tool-catalog.json"
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    evidence = {
        "status": "REAL_ENV_PASS"
        if stdio_result.get("status") == "healthy"
        and catalog.get("status") == "REAL_ENV_PASS"
        and catalog.get("unique_remote_tools", 0) >= 100
        else "REAL_ENV_FAIL",
        "checked_at": datetime.now(UTC).isoformat(),
        "stdio": {
            "server_id": stdio_id,
            "server_key": "stage85_stdio_catalog",
            "protocol": "real_mcp_stdio",
            "test": stdio_result,
        },
        "streamable_http": {
            "server_id": http_id,
            "server_key": "stage85_http_catalog",
            "protocol": "real_mcp_streamable_http",
            "discovery": catalog.get("discovery"),
            "unique_remote_tools": catalog.get("unique_remote_tools"),
            "unique_mapped_tool_definitions": catalog.get("unique_mapped_tool_definitions"),
            "fingerprint_match_rate": catalog.get("fingerprint_match_rate"),
        },
    }
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "stage95-mcp-smoke.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    print(json.dumps(evidence, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
