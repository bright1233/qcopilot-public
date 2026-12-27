from fastapi import APIRouter, Depends

from app.api.v1 import (
    agent,
    algorithms,
    auth,
    conversations,
    copilot,
    data,
    data_query,
    data_sources,
    gis_tools,
    knowledge,
    layers,
    mcp,
    memories,
    missions,
    notifications,
    operator_skills,
    projects,
    query_results,
    reports,
    run_governance,
    search,
    spatial_regions,
    storage,
    system_settings,
    tasks,
    users,
    workflow_engine,
    workflow_runs,
    workflows,
)
from app.core.config import get_settings
from app.core.security import get_current_user

api_router = APIRouter(prefix=get_settings().api_prefix)
_auth_dependencies = [Depends(get_current_user)]
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(
    projects.router, prefix="/projects", tags=["projects"], dependencies=_auth_dependencies
)
api_router.include_router(
    query_results.router,
    prefix="/query-results",
    tags=["query-results"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    layers.router, prefix="/projects", tags=["layers"], dependencies=_auth_dependencies
)
api_router.include_router(
    data.router, prefix="/data", tags=["data"], dependencies=_auth_dependencies
)
api_router.include_router(
    data_query.router,
    prefix="/data-query",
    tags=["data-query"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    spatial_regions.router,
    prefix="/spatial-regions",
    tags=["spatial-regions"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    data_sources.router,
    prefix="/data-sources",
    tags=["data-sources"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    knowledge.router, prefix="/knowledge", tags=["knowledge"], dependencies=_auth_dependencies
)
# Dify-shaped compatibility surface. The implementation remains shared with
# the legacy /knowledge endpoints so existing QCopilot consumers can migrate
# without a flag day.
api_router.include_router(
    knowledge.router, prefix="/datasets", tags=["datasets"], dependencies=_auth_dependencies
)
api_router.include_router(
    gis_tools.router, prefix="/gis-tools", tags=["gis-tools"], dependencies=_auth_dependencies
)
api_router.include_router(
    algorithms.router, prefix="/algorithms", tags=["algorithms"], dependencies=_auth_dependencies
)
api_router.include_router(
    operator_skills.router,
    prefix="/operator-skills",
    tags=["operator-skills"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    workflow_engine.router,
    prefix="/workflows",
    tags=["workflow-engine"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    workflow_runs.router,
    prefix="/workflow-runs",
    tags=["workflow-runs"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    workflows.router, prefix="/workflows", tags=["workflows"], dependencies=_auth_dependencies
)
api_router.include_router(
    reports.router, prefix="/reports", tags=["reports"], dependencies=_auth_dependencies
)
api_router.include_router(
    search.router, prefix="/search", tags=["search"], dependencies=_auth_dependencies
)
api_router.include_router(
    notifications.router,
    prefix="/notifications",
    tags=["notifications"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    system_settings.router,
    prefix="/system/settings",
    tags=["system-settings"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    run_governance.router,
    prefix="/system/run-governance",
    tags=["run-governance"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    storage.router, prefix="/storage", tags=["storage"], dependencies=_auth_dependencies
)
api_router.include_router(mcp.router, prefix="/mcp", tags=["mcp"], dependencies=_auth_dependencies)
api_router.include_router(
    tasks.router, prefix="/tasks", tags=["tasks"], dependencies=_auth_dependencies
)
api_router.include_router(
    agent.router, prefix="/agent", tags=["agent"], dependencies=_auth_dependencies
)
api_router.include_router(
    conversations.router,
    prefix="/conversations",
    tags=["conversations"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    copilot.router, prefix="/copilot", tags=["copilot"], dependencies=_auth_dependencies
)
api_router.include_router(
    missions.router, prefix="/missions", tags=["missions"], dependencies=_auth_dependencies
)
api_router.include_router(
    memories.router, prefix="/memory", tags=["memory"], dependencies=_auth_dependencies
)
api_router.include_router(
    memories.sessions_router,
    prefix="/sessions",
    tags=["memory"],
    dependencies=_auth_dependencies,
)
api_router.include_router(
    users.router, prefix="/users", tags=["users"], dependencies=_auth_dependencies
)
