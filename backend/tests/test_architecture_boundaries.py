import ast
from pathlib import Path

APP_ROOT = Path(__file__).parents[1] / "app"
REPO_ROOT = APP_ROOT.parents[1]

# These are pre-existing migration hotspots.  They are intentionally kept in
# an explicit allowlist while the application-service split is delivered in
# small, contract-tested slices.  A new Router must not add another direct
# engine/session/query construction site.
DIRECT_QUERY_ROUTER_ALLOWLIST = {
    "data_sources.py",
    "knowledge.py",
    "layers.py",
    "mcp.py",
    "notifications.py",
    "system_settings.py",
}

# Staged ceilings prevent the known hotspots from growing while their
# responsibilities are being moved into application services. Knowledge has
# completed its first Router split and now enforces the planned C-02 target.
HOTSPOT_LINE_BUDGETS = {
    "backend/app/api/v1/knowledge.py": 1_200,
    "backend/app/repositories/governance.py": 1_350,
    "src/services/copilot.service.ts": 400,
    "src/components/copilot/QCopilotPanel.vue": 1_000,
    "src/types/index.ts": 120,
}


def _python_files(root: Path) -> list[Path]:
    return [path for path in root.rglob("*.py") if "__pycache__" not in path.parts]


def test_domain_code_uses_platform_celery_entrypoint() -> None:
    legacy_path = APP_ROOT / "workflow" / "celery_app.py"
    for path in _python_files(APP_ROOT):
        if path == legacy_path:
            continue
        content = path.read_text(encoding="utf-8")
        assert "app.workflow.celery_app" not in content, path


def test_workflow_has_no_direct_mission_worker_dependency() -> None:
    for path in _python_files(APP_ROOT / "workflow"):
        content = path.read_text(encoding="utf-8")
        assert "app.mission.worker" not in content, path


def test_platform_does_not_import_domain_implementation_modules() -> None:
    forbidden = ("app.workflow", "app.mission", "app.reporting", "app.mcp")
    for path in _python_files(APP_ROOT / "platform"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        imported = {
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module
        }
        imported.update(
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        )
        assert not any(
            module == token or module.startswith(f"{token}.")
            for module in imported
            for token in forbidden
        ), path


def test_api_routers_do_not_introduce_new_direct_database_construction() -> None:
    """Keep the existing migration allowlist from expanding silently."""

    forbidden_imports = {"build_engine", "create_engine", "sessionmaker"}
    forbidden_query_names = {"select", "text"}
    for path in sorted((APP_ROOT / "api" / "v1").glob("*.py")):
        if path.name in DIRECT_QUERY_ROUTER_ALLOWLIST:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                imported_names = {alias.name for alias in node.names}
                assert not imported_names.intersection(forbidden_imports), path
                if node.module.startswith("sqlalchemy"):
                    assert not imported_names.intersection(forbidden_query_names), path
            elif isinstance(node, ast.Import):
                assert not any(
                    alias.name in {"sqlalchemy", "sqlalchemy.orm"} for alias in node.names
                ), path


def test_knowledge_router_uses_runtime_for_infrastructure_construction() -> None:
    path = APP_ROOT / "api" / "v1" / "knowledge.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert not imported.intersection({"build_engine", "create_engine", "sessionmaker"})
    assert "knowledge_runtime" in imported


def test_hotspot_line_budgets_prevent_regression() -> None:
    for relative_path, budget in HOTSPOT_LINE_BUDGETS.items():
        path = REPO_ROOT / relative_path
        assert path.exists(), path
        assert len(path.read_text(encoding="utf-8").splitlines()) <= budget, (
            f"{relative_path} exceeds staged line budget {budget}"
        )
