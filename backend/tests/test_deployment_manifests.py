from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_ROOT = PROJECT_ROOT / "deploy"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_required_deployment_materials_exist() -> None:
    required = (
        DEPLOY_ROOT / "docker" / "Dockerfile.backend",
        DEPLOY_ROOT / "docker" / "Dockerfile.frontend",
        DEPLOY_ROOT / "docker" / "docker-compose.yml",
        DEPLOY_ROOT / "k8s" / "backend-deployment.yaml",
        DEPLOY_ROOT / "k8s" / "worker-deployment.yaml",
        DEPLOY_ROOT / "k8s" / "service.yaml",
        DEPLOY_ROOT / "k8s" / "ingress.yaml",
        DEPLOY_ROOT / "k8s" / "configmap.yaml",
        DEPLOY_ROOT / "k8s" / "secret.example.yaml",
        DEPLOY_ROOT / "k8s" / "hpa.yaml",
        PROJECT_ROOT / "backend" / ".env.production.example",
    )
    missing = [str(path.relative_to(PROJECT_ROOT)) for path in required if not path.is_file()]
    assert not missing, f"missing deployment materials: {missing}"


def test_containers_are_non_root_and_have_health_checks() -> None:
    backend = _read(DEPLOY_ROOT / "docker" / "Dockerfile.backend")
    frontend = _read(DEPLOY_ROOT / "docker" / "Dockerfile.frontend")
    assert "USER qcopilot" in backend
    assert "HEALTHCHECK" in backend
    assert "USER qcopilot" in frontend
    assert "nginx" in frontend


def test_compose_externalizes_stateful_services() -> None:
    compose = _read(DEPLOY_ROOT / "docker" / "docker-compose.yml")
    assert "  backend:" in compose
    assert "  worker:" in compose
    assert "  frontend:" in compose
    assert "env_file:" in compose
    assert "backend/.env.production" in compose
    assert "postgres:" not in compose
    assert "rabbitmq:" not in compose


def test_compose_backend_enables_mission_outbox_path() -> None:
    compose = _read(DEPLOY_ROOT / "docker" / "docker-compose.yml")
    backend_block = compose.split("\n  worker:", 1)[0]
    assert 'QCOPILOT_OUTBOX_ENABLED: "true"' in backend_block
    assert "  outbox-dispatcher:" in compose


def test_k8s_materials_enforce_external_state_and_probe_routes() -> None:
    backend = _read(DEPLOY_ROOT / "k8s" / "backend-deployment.yaml")
    workers = _read(DEPLOY_ROOT / "k8s" / "worker-deployment.yaml")
    config = _read(DEPLOY_ROOT / "k8s" / "configmap.yaml")
    secret = _read(DEPLOY_ROOT / "k8s" / "secret.example.yaml")
    hpa = _read(DEPLOY_ROOT / "k8s" / "hpa.yaml")
    assert "/health" in backend and "/ready" in backend
    assert "persistentvolumeclaim" in backend.lower()
    assert "emptydir" not in backend.lower()
    assert "mission.default" not in workers and "mcp.local" in workers
    assert "QCOPILOT_REPOSITORY: postgres" in config
    assert "QCOPILOT_WORKFLOW_EXECUTOR: celery" in config
    assert "QCOPILOT_SOURCE_REVISION: REPLACE_WITH_SOURCE_REVISION" in config
    assert "QCOPILOT_CONFIG_REVISION: REPLACE_WITH_CONFIG_REVISION" in config
    assert "QCOPILOT_MIGRATION_HEAD: REPLACE_WITH_MIGRATION_HEAD" in config
    assert "QCOPILOT_IMAGE_DIGEST: REPLACE_WITH_IMAGE_DIGEST" in config
    assert "STAGE4_SCHEMA_NAME: qcopilot_stage4" in config
    assert "STAGE4_QUERY_ROLE: qcopilot_stage4_reader" in config
    assert "REPLACE_WITH" in secret
    assert "autoscaling/v2" in hpa


def test_production_env_template_enforces_stage4_query_role() -> None:
    env_template = _read(PROJECT_ROOT / "backend" / ".env.production.example")
    assert "STAGE4_SCHEMA_NAME=qcopilot_stage4" in env_template
    assert "STAGE4_QUERY_ROLE=qcopilot_stage4_reader" in env_template
