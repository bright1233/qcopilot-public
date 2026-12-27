from pathlib import Path

from app.schemas.models import DataAssetRead, KnowledgeBaseRead, LayerRead, ReportRead, WorkflowRead


def test_phase6_provenance_contracts_are_explicit() -> None:
    asset = DataAssetRead(
        id="asset-1",
        name="演示数据",
        type="vector",
        source="seed",
        project="project-1",
        updated_at="2026-09-25T00:00:00Z",
        status="published",
        is_demo=True,
        seed_version="stage75-v1",
        source_type="fixture",
        source_description="隔离验收夹具",
    )
    layer = LayerRead(
        id="layer-1",
        name="坡度",
        type="raster",
        project_id="project-1",
        bounds=[0, 0, 10, 10],
        source_type="workflow_artifact",
        status="healthy",
        elevation_status="unconfigured",
    )
    knowledge = KnowledgeBaseRead(
        id="kb-1",
        name="地矿库",
        description="",
        updated_at="2026-09-25T00:00:00Z",
        status="ready",
        index_version="idx-2",
        degraded=False,
    )
    workflow = WorkflowRead(
        id="workflow-1",
        project_id="project-1",
        name="分析",
        description="",
        category="raster",
        updated_at="2026-09-25T00:00:00Z",
        creator="user-1",
        status="draft",
        source_type="ai_generated",
    )
    report = ReportRead(
        id="report-1",
        report_id="report-1",
        run_id="run-1",
        artifact_id="artifact-1",
        name="报告",
        template="template-1",
        status="completed",
        progress=100,
        created_at="2026-09-25T00:00:00Z",
        project="project-1",
    )
    assert asset.is_demo and asset.seed_version == "stage75-v1"
    assert layer.bounds == [0.0, 0.0, 10.0, 10.0]
    assert knowledge.index_version == "idx-2"
    assert workflow.source_type == "ai_generated"
    assert (report.report_id, report.run_id, report.artifact_id) == (
        "report-1",
        "run-1",
        "artifact-1",
    )


def test_release_manifest_covers_all_worker_queues() -> None:
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from validate_release_manifest import validate

    result = validate(root / "deploy" / "k8s", strict=False)
    assert result["missing_deployments"] == []
    assert result["missing_queues"] == []
    assert result["status"] == "PENDING_EXTERNAL"


def test_monitoring_rules_are_part_of_the_kustomize_release() -> None:
    root = Path(__file__).resolve().parents[2]
    kustomization = (root / "deploy" / "k8s" / "kustomization.yaml").read_text(encoding="utf-8")
    monitoring = (root / "deploy" / "k8s" / "monitoring.yaml").read_text(encoding="utf-8")

    assert "- monitoring.yaml" in kustomization
    for alert in (
        "QCopilotApiErrorRateHigh",
        "QCopilotApiLatencyHigh",
        "QCopilotRateLimiterUnavailable",
        "QCopilotCeleryFailureRateHigh",
        "QCopilotOutboxRetrying",
        "QCopilotQueueBacklogHigh",
    ):
        assert f"alert: {alert}" in monitoring
        assert "owner: platform-oncall" in monitoring
        assert "response_window:" in monitoring


def test_target_preflight_reports_static_monitoring_ready() -> None:
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from target_release_preflight import _monitoring_probe

    result = _monitoring_probe(root / "deploy" / "k8s")

    assert result["configured"] is True
    assert result["kustomize_wired"] is True
    assert result["target_prometheus_connected"] is False
    assert set(result["alert_metadata"]) == {
        "QCopilotApiErrorRateHigh",
        "QCopilotApiLatencyHigh",
        "QCopilotRateLimiterUnavailable",
        "QCopilotCeleryFailureRateHigh",
        "QCopilotOutboxRetrying",
        "QCopilotQueueBacklogHigh",
    }
    assert all(
        metadata["owner"] == "platform-oncall"
        and metadata["response_window"] in {"15m", "30m"}
        for metadata in result["alert_metadata"].values()
    )


def test_p6_preflight_evidence_keeps_monitoring_metadata(tmp_path) -> None:
    import json
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from target_release_preflight import _monitoring_probe, write_phase_preflight_evidence

    report = {
        "checked_at": "2026-10-06T00:00:00+00:00",
        "blockers": [],
        "monitoring": _monitoring_probe(root / "deploy" / "k8s"),
    }
    written = write_phase_preflight_evidence(report, tmp_path)
    p6_path = next(Path(path) for path in written if "p6-monitoring-preflight" in path)
    payload = json.loads(p6_path.read_text(encoding="utf-8"))

    assert payload["status"] == "PRECONDITION_READY"
    assert payload["monitoring"]["alert_metadata"]["QCopilotRateLimiterUnavailable"] == {
        "owner": "platform-oncall",
        "response_window": "15m",
    }


def test_target_preflight_build_report_is_importable_from_repo_root() -> None:
    """The preflight API is usable by orchestration code, not only as a script."""

    import json
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[2]
    probe = (
        "from pathlib import Path; import json; "
        "from scripts.target_release_preflight import build_report; "
        "print(json.dumps(build_report(Path('deploy/k8s'))))"
    )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            probe,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    report = json.loads(result.stdout)

    assert report["status"] == "BLOCKED_EXTERNAL"
    assert report["monitoring"]["configured"] is True


def test_target_preflight_uses_stable_default_output_path() -> None:
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from target_release_preflight import DEFAULT_OUTPUT

    assert DEFAULT_OUTPUT == Path("runtime") / "target-release-preflight.json"


def test_target_preflight_requires_dedicated_stage4_query_role() -> None:
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from target_release_preflight import REQUIRED_EXTERNAL_INPUTS

    assert "STAGE4_QUERY_ROLE" in REQUIRED_EXTERNAL_INPUTS["database"]


def test_target_preflight_rejects_placeholder_external_inputs(monkeypatch) -> None:
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from target_release_preflight import _configured

    monkeypatch.setenv("DATABASE_URL", "REPLACE_WITH_MANAGED_POSTGRES_URL")
    assert _configured("DATABASE_URL") is False
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://target/db")
    assert _configured("DATABASE_URL") is True


def test_target_preflight_env_file_loads_values_without_overriding_process(
    monkeypatch, tmp_path
) -> None:
    import os
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from target_release_preflight import _load_env_file

    original_values = {
        name: os.environ.get(name) for name in ("STAGE4_QUERY_ROLE", "REDIS_URL")
    }
    monkeypatch.delenv("STAGE4_QUERY_ROLE", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://process/db")
    env_file = tmp_path / "target.env"
    env_file.write_text(
        "DATABASE_URL=postgresql+psycopg://file/db\n"
        "STAGE4_QUERY_ROLE=qcopilot_stage4_reader\n"
        "export REDIS_URL='redis://target/0'\n",
        encoding="utf-8",
    )

    try:
        result = _load_env_file(env_file)

        assert result["loaded"] is True
        assert result["invalid_lines"] == []
        assert result["loaded_entries"] == 3
        assert os.environ["DATABASE_URL"] == "postgresql+psycopg://process/db"
        assert os.environ["STAGE4_QUERY_ROLE"] == "qcopilot_stage4_reader"
    finally:
        for name, original in original_values.items():
            if original is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = original


def test_target_preflight_env_file_handles_bom_and_fails_closed(
    monkeypatch, tmp_path
) -> None:
    import os
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from target_release_preflight import _load_env_file

    missing = _load_env_file(tmp_path / "missing.env")
    assert missing["loaded"] is False
    assert missing["missing"] is True

    monkeypatch.setenv("BOM_DATABASE_URL", "")
    env_file = tmp_path / "target-bom.env"
    env_file.write_text(
        "\ufeffBOM_DATABASE_URL=postgresql+psycopg://target/db\n"
        "not-an-assignment\n"
        "INVALID NAME=value\n",
        encoding="utf-8",
    )

    result = _load_env_file(env_file)

    assert result["loaded"] is True
    assert result["loaded_entries"] == 1
    assert result["invalid_lines"] == [2, 3]
    assert _load_env_file(env_file)["invalid_lines"] == [2, 3]
    assert os.environ["BOM_DATABASE_URL"] == "postgresql+psycopg://target/db"


def test_knowledge_health_reports_optional_parser_capabilities() -> None:
    from app.rag.ingestion.celery_tasks import _parser_capabilities

    capabilities = _parser_capabilities()

    assert set(capabilities) == {
        "pymupdf",
        "docling",
        "mineru_prepared_output",
        "raw_pdf_parser",
    }
    assert capabilities["mineru_prepared_output"] is True
    assert capabilities["raw_pdf_parser"] == (
        capabilities["pymupdf"] or capabilities["docling"]
    )


def test_release_overlay_replaces_every_worker_image(tmp_path) -> None:
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from render_release_overlay import render_overlay

    digest = "a" * 64
    images = {
        "backend": f"registry.example.com/qcopilot/backend@sha256:{digest}",
        "frontend": f"registry.example.com/qcopilot/frontend@sha256:{digest}",
        "report": f"registry.example.com/qcopilot/report@sha256:{digest}",
        "qgis": f"registry.example.com/qcopilot/qgis@sha256:{digest}",
    }
    summary = render_overlay(root / "deploy" / "k8s", tmp_path / "release-k8s", images)
    from validate_release_manifest import validate

    assert summary["mutable_images"] == []
    assert all(value > 0 for value in summary["replacements"].values())
    assert (tmp_path / "release-k8s" / "release-overlay.json").is_file()
    validation = validate(tmp_path / "release-k8s", strict=False)
    assert validation["missing_image_overrides"] == []
    assert validation["mutable_manifest_images"] == []


def test_release_overlay_can_be_strictly_validated_from_manifest_digests(
    tmp_path, monkeypatch
) -> None:
    import json
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from render_release_overlay import render_overlay
    from validate_release_manifest import validate

    digest = "e" * 64
    output = tmp_path / "release-k8s"
    render_overlay(
        root / "deploy" / "k8s",
        output,
        {
            "backend": f"registry.example.com/qcopilot/backend@sha256:{digest}",
            "frontend": f"registry.example.com/qcopilot/frontend@sha256:{digest}",
            "report": f"registry.example.com/qcopilot/report-worker@sha256:{digest}",
            "qgis": f"registry.example.com/qcopilot/qgis-worker@sha256:{digest}",
        },
        runtime_metadata={
            "source_revision": "test-source",
            "config_revision": "test-config",
            "migration_head": "test-migration",
        },
    )
    image_names = {
        "backend": "registry.example.com/qcopilot/backend",
        "frontend": "registry.example.com/qcopilot/frontend",
        "report": "registry.example.com/qcopilot/report-worker",
        "qgis": "registry.example.com/qcopilot/qgis-worker",
    }
    sbom_entries = []
    report_entries = []
    for kind, name in image_names.items():
        image = f"{name}@sha256:{digest}"
        sbom_name = f"{kind}.sbom.json"
        report_name = f"{kind}.sarif"
        (tmp_path / sbom_name).write_text("{}", encoding="utf-8")
        (tmp_path / report_name).write_text("{}", encoding="utf-8")
        sbom_entries.append({"name": kind, "image": image, "sbom": sbom_name})
        report_entries.append({"report": report_name, "image": image})
    sbom_path = tmp_path / "sbom-index.json"
    report_path = tmp_path / "vulnerability-index.json"
    sbom_path.write_text(json.dumps({"images": sbom_entries}), encoding="utf-8")
    report_path.write_text(json.dumps({"reports": report_entries}), encoding="utf-8")
    monkeypatch.setenv("QCOPILOT_SBOM_PATH", str(sbom_path))
    monkeypatch.setenv("QCOPILOT_VULNERABILITY_REPORT_PATH", str(report_path))

    result = validate(output, strict=True)

    assert result["status"] == "PASS"
    assert result["missing_image_overrides"] == []


def test_release_manifest_requires_runtime_version_metadata_in_strict_mode(tmp_path) -> None:
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from render_release_overlay import render_overlay
    from validate_release_manifest import validate

    digest = "d" * 64
    output = tmp_path / "release-k8s"
    render_overlay(
        root / "deploy" / "k8s",
        output,
        {
            "backend": f"registry.example.com/qcopilot/backend@sha256:{digest}",
            "frontend": f"registry.example.com/qcopilot/frontend@sha256:{digest}",
            "report": f"registry.example.com/qcopilot/report-worker@sha256:{digest}",
            "qgis": f"registry.example.com/qcopilot/qgis-worker@sha256:{digest}",
        },
    )

    result = validate(output, strict=True)

    assert result["status"] == "FAIL"
    assert result["missing_runtime_metadata"] == [
        "QCOPILOT_CONFIG_REVISION",
        "QCOPILOT_MIGRATION_HEAD",
        "QCOPILOT_SOURCE_REVISION",
    ]


def test_release_manifest_rejects_runtime_image_digest_mismatch(tmp_path) -> None:
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from render_release_overlay import render_overlay
    from validate_release_manifest import validate

    good = "a" * 64
    output = tmp_path / "release-k8s"
    render_overlay(
        root / "deploy" / "k8s",
        output,
        {
            "backend": f"registry.example.com/qcopilot/backend@sha256:{good}",
            "frontend": f"registry.example.com/qcopilot/frontend@sha256:{good}",
            "report": f"registry.example.com/qcopilot/report-worker@sha256:{good}",
            "qgis": f"registry.example.com/qcopilot/qgis-worker@sha256:{good}",
        },
        runtime_metadata={
            "source_revision": "test-source",
            "config_revision": "test-config",
            "migration_head": "test-migration",
        },
    )
    configmap = output / "configmap.yaml"
    configmap.write_text(
        configmap.read_text(encoding="utf-8").replace(good, "b" * 64),
        encoding="utf-8",
    )

    result = validate(output, strict=True)

    assert result["status"] == "FAIL"
    assert result["runtime_image_digest_mismatch"] is True


def test_release_manifest_surfaces_evidence_producer_status(tmp_path, monkeypatch) -> None:
    import json
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from render_release_overlay import render_overlay
    from validate_release_manifest import validate

    digest = "f" * 64
    output = tmp_path / "release-k8s"
    image_names = {
        "backend": "registry.example.com/qcopilot/backend",
        "frontend": "registry.example.com/qcopilot/frontend",
        "report": "registry.example.com/qcopilot/report-worker",
        "qgis": "registry.example.com/qcopilot/qgis-worker",
    }
    render_overlay(
        root / "deploy" / "k8s",
        output,
        {kind: f"{name}@sha256:{digest}" for kind, name in image_names.items()},
        runtime_metadata={
            "source_revision": "test-source",
            "config_revision": "test-config",
            "migration_head": "test-migration",
        },
    )
    sbom_entries = []
    for kind, name in image_names.items():
        sbom_name = f"{kind}.sbom.json"
        (tmp_path / sbom_name).write_text("{}", encoding="utf-8")
        sbom_entries.append(
            {"name": kind, "image": f"{name}@sha256:{digest}", "sbom": sbom_name}
        )
    sbom_path = tmp_path / "sbom-index.json"
    report_path = tmp_path / "vulnerability-index.json"
    sbom_path.write_text(json.dumps({"images": sbom_entries}), encoding="utf-8")
    report_path.write_text(
        json.dumps({"status": "BLOCKED_AUTHENTICATION", "reports": []}), encoding="utf-8"
    )
    monkeypatch.setenv("QCOPILOT_SBOM_PATH", str(sbom_path))
    monkeypatch.setenv("QCOPILOT_VULNERABILITY_REPORT_PATH", str(report_path))

    result = validate(output, strict=True)

    assert result["status"] == "FAIL"
    assert "vulnerability_report_status:BLOCKED_AUTHENTICATION" in result["invalid_evidence"]


def test_release_manifest_rejects_environment_digest_mismatch(tmp_path, monkeypatch) -> None:
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from render_release_overlay import render_overlay
    from validate_release_manifest import validate

    good = "1" * 64
    bad = "2" * 64
    output = tmp_path / "release-k8s"
    render_overlay(
        root / "deploy" / "k8s",
        output,
        {
            "backend": f"registry.example.com/qcopilot/backend@sha256:{good}",
            "frontend": f"registry.example.com/qcopilot/frontend@sha256:{good}",
            "report": f"registry.example.com/qcopilot/report-worker@sha256:{good}",
            "qgis": f"registry.example.com/qcopilot/qgis-worker@sha256:{good}",
        },
        runtime_metadata={
            "source_revision": "test-source",
            "config_revision": "test-config",
            "migration_head": "test-migration",
        },
    )
    monkeypatch.setenv(
        "QCOPILOT_BACKEND_IMAGE",
        f"registry.example.com/qcopilot/backend@sha256:{bad}",
    )

    result = validate(output, strict=True)

    assert result["status"] == "FAIL"
    assert result["manifest_image_mismatches"] == ["backend"]


def test_release_manifest_rejects_evidence_for_a_different_image_digest(
    tmp_path, monkeypatch
) -> None:
    import json
    import sys

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "scripts"))
    from validate_release_manifest import validate

    digest = "a" * 64
    stale = "b" * 64
    images = [
        {
            "name": name,
            "image": f"qcopilot/{name}:stage9@sha256:{stale}",
            "sbom": f"{name}.sbom.json",
        }
        for name in ("backend", "frontend", "report", "qgis")
    ]
    reports = [
        {"report": f"{name}.vulnerability.sarif", "image": f"qcopilot/{name}:stage9@sha256:{stale}"}
        for name in ("backend", "frontend", "report", "qgis")
    ]
    sbom_path = tmp_path / "sbom.json"
    vulnerability_path = tmp_path / "vulnerability.json"
    sbom_path.write_text(json.dumps({"images": images}), encoding="utf-8")
    vulnerability_path.write_text(json.dumps({"reports": reports}), encoding="utf-8")
    for variable, name in (
        ("QCOPILOT_BACKEND_IMAGE", "backend"),
        ("QCOPILOT_FRONTEND_IMAGE", "frontend"),
        ("QCOPILOT_REPORT_IMAGE", "report"),
        ("QCOPILOT_QGIS_IMAGE", "qgis"),
    ):
        monkeypatch.setenv(variable, f"qcopilot/{name}:stage9@sha256:{digest}")
    monkeypatch.setenv("QCOPILOT_SBOM_PATH", str(sbom_path))
    monkeypatch.setenv("QCOPILOT_VULNERABILITY_REPORT_PATH", str(vulnerability_path))

    result = validate(root / "deploy" / "k8s", strict=True)

    assert result["status"] == "FAIL"
    assert "sbom:backend" in result["stale_evidence"]
    assert "vulnerability_report:backend" in result["stale_evidence"]
    assert "sbom_artifact:backend" in result["invalid_evidence"]
