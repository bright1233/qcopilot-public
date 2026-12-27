from __future__ import annotations

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCENARIO_ROOT = PROJECT_ROOT / "data" / "shandong_zhaoyuan_gold_targeting"
MANIFEST_PATH = SCENARIO_ROOT / "metadata" / "manifest.json"


def test_zhaoyuan_real_scenario_manifest_contains_required_sources() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    counts = manifest["counts"]
    sources = manifest["sources"]

    assert manifest["scenario_id"] == "shandong_zhaoyuan_gold_targeting"
    assert manifest["quality"]["synthetic_features"] is False
    assert counts["gold_deposits"] == 2
    assert counts["active_faults"] == 73
    assert counts["active_faults_source_total"] == 1470
    assert sources["active_faults"].startswith("https://ggfw.sddzj.gov.cn/")
    assert sources["ore_control_knowledge"].startswith("https://xbdz.net.cn/")


def test_zhaoyuan_real_scenario_files_are_hashed_and_present() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    file_records = manifest["files"]
    required = {
        "processed\\deposits\\zhaoyuan_gold_deposits.geojson",
        "processed\\context\\zhaoyuan_active_faults.geojson",
        "raw\\knowledge\\zhaoping_fault_gold_mineralization_2025.pdf",
        "processed\\dem\\zhaoyuan_elevation_utm51.tif",
    }

    indexed = {item["path"]: item for item in file_records}
    assert required <= indexed.keys()
    for relative_path in required:
        record = indexed[relative_path]
        assert record["bytes"] > 0
        assert len(record["sha256"]) == 64
        assert (SCENARIO_ROOT / Path(relative_path)).is_file()
