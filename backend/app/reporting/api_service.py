"""Real Stage 7 Report Agent application service and REST orchestration."""

from __future__ import annotations

from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import build_engine
from app.reporting.planner import ReportPlanner
from app.reporting.registry import (
    build_default_report_type_registry,
    build_default_template_definition_registry,
)
from app.reporting.template_resolver import TemplateResolver

from .errors import ReportAgentError
from .execution_service import ReportExecutionMixin
from .rendering_service import ReportRenderingMixin
from .template_service import ReportTemplateOperationsMixin


class ReportAgentService(
    ReportTemplateOperationsMixin,
    ReportExecutionMixin,
    ReportRenderingMixin,
):
    """Coordinates real report planning, runtime, workers and rendering."""

    def __init__(
        self,
        database_url: str | None = None,
        *,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.database_url = (
            database_url
            or self.settings.report_database_url
            or self.settings.stage4_database_url
        )
        self.engine = build_engine(self.database_url, settings=self.settings)
        self.session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        # The company geology prospectivity template is enabled for the real
        # service instance; unit callers can still request the historical
        # default registries for compatibility.
        self.report_types = build_default_report_type_registry(include_company=True)
        self.templates = build_default_template_definition_registry(include_company=True)
        self.template_resolver = TemplateResolver(self.report_types)
        self.planner = ReportPlanner()


__all__ = ["ReportAgentError", "ReportAgentService"]
