"""Priority-based template selection with explicit ambiguity handling."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.reporting.domain import ReportTemplate, ReportTemplateDefinition, ReportTemplateVersion
from app.reporting.registry import ReportTypeRegistry


class TemplateCatalogItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template: ReportTemplate
    version: ReportTemplateVersion
    definition: ReportTemplateDefinition


class TemplateResolution(BaseModel):
    status: Literal["resolved", "waiting_user", "missing"]
    selected: TemplateCatalogItem | None = None
    candidates: list[TemplateCatalogItem] = Field(default_factory=list)
    reason: str = ""
    priority: str | None = None


class TemplateResolver:
    def __init__(self, report_types: ReportTypeRegistry) -> None:
        self.report_types = report_types

    def resolve(
        self,
        *,
        report_type: str,
        candidates: list[TemplateCatalogItem],
        project_id: str | None = None,
        organization_id: str | None = None,
        explicit_template_id: str | None = None,
        explicit_template_version: int | None = None,
    ) -> TemplateResolution:
        report_definition = self.report_types.get(report_type)
        matching = [
            item
            for item in candidates
            if item.template.report_type == report_type
            and item.definition.report_type == report_type
            and item.template.status != "archived"
        ]

        if explicit_template_id:
            explicit = [item for item in matching if item.template.id == explicit_template_id]
            if explicit_template_version is not None:
                explicit = [
                    item for item in explicit if item.version.version == explicit_template_version
                ]
            return self._finish(explicit, "explicit", "explicit template is not available")

        project_matches = [
            item
            for item in matching
            if item.template.scope_type == "project"
            and item.template.project_id == project_id
        ]
        if project_matches:
            return self._finish(project_matches, "project", "multiple project templates match")

        if report_definition.default_template_id:
            defaults = [
                item
                for item in matching
                if item.template.id == report_definition.default_template_id
            ]
            if defaults:
                return self._finish(
                    defaults,
                    "report_type_default",
                    "multiple default template versions match",
                )

        organization_matches = [
            item
            for item in matching
            if item.template.scope_type == "organization"
            and item.template.organization_id == organization_id
        ]
        if organization_matches:
            return self._finish(
                organization_matches,
                "organization",
                "multiple organization templates match",
            )

        system_matches = [
            item for item in matching if item.template.scope_type == "system"
        ]
        return self._finish(system_matches, "system", "no system template matches")

    @staticmethod
    def _finish(
        candidates: list[TemplateCatalogItem], priority: str, missing_reason: str
    ) -> TemplateResolution:
        if not candidates:
            return TemplateResolution(status="missing", reason=missing_reason, priority=priority)
        if len(candidates) > 1:
            ordered = sorted(candidates, key=lambda item: (item.template.id, item.version.version))
            return TemplateResolution(
                status="waiting_user",
                candidates=ordered,
                reason="multiple templates match; explicit user selection is required",
                priority=priority,
            )
        return TemplateResolution(
            status="resolved",
            selected=candidates[0],
            candidates=candidates,
            reason="template resolved by priority",
            priority=priority,
        )
