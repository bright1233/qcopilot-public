import json
import re
from pathlib import Path

from app.main import app

CONTRACT_DIR = Path(__file__).parents[2] / "docs" / "contracts"


def test_knowledge_contract_snapshot_covers_legacy_and_datasets_paths() -> None:
    snapshot = json.loads(
        (CONTRACT_DIR / "knowledge-openapi.snapshot.json").read_text(encoding="utf-8")
    )
    paths = set(snapshot["paths"])
    assert "/api/v1/knowledge" in paths
    assert "/api/v1/datasets" in paths
    live_paths = {
        path
        for path in app.openapi()["paths"]
        if path.startswith("/api/v1/knowledge") or path.startswith("/api/v1/datasets")
    }
    assert live_paths == paths


def test_knowledge_response_samples_are_stable_and_scrubbed() -> None:
    samples_path = CONTRACT_DIR / "knowledge-response-samples.json"
    samples = json.loads(samples_path.read_text(encoding="utf-8"))
    assert {
        "/api/v1/knowledge?project_id=project_001",
        "/api/v1/datasets?project_id=project_001",
        "/api/v1/knowledge/kb_7f8e2b9a/documents",
        "/api/v1/datasets/kb_7f8e2b9a/documents",
    } <= set(samples)
    serialized = json.dumps(samples, ensure_ascii=False)
    assert "<request-id>" in serialized
    assert not re.search(r"req_[0-9a-f]{8,}|trace_[0-9a-f]{8,}", serialized)
