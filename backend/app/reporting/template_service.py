"""Template catalog and persistence operations for the report facade."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select

from app.db.models import ReportTemplate as ReportTemplateRow
from app.db.models import ReportTemplateVersion as ReportTemplateVersionRow
from app.reporting.domain import (
    ReportTemplate,
    ReportTemplateDefinition,
    ReportTemplateVersion,
)
from app.reporting.template_resolver import TemplateCatalogItem
from app.schemas.reporting import (
    ReportTemplateCreateRequest,
    ReportTemplateSearchRequest,
    ReportTemplateUpdateRequest,
)

from .errors import ReportAgentError


class ReportTemplateOperationsMixin:
    def search_templates(self, request: ReportTemplateSearchRequest) -> dict[str, Any]:
        try:
            report_type = self.report_types.get(request.report_type)
        except KeyError as exc:
            raise ReportAgentError(str(exc), code="unknown_report_type") from exc
        candidates = self._catalog(request.report_type)
        resolution = self.template_resolver.resolve(
            report_type=request.report_type,
            candidates=candidates,
            project_id=request.project_id,
            explicit_template_id=request.template_id,
            explicit_template_version=request.template_version,
        )
        return {
            "status": resolution.status,
            "reportType": report_type.type_id,
            "reason": resolution.reason,
            "priority": resolution.priority,
            "candidates": [self._catalog_item(item) for item in resolution.candidates],
            "selected": self._catalog_item(resolution.selected) if resolution.selected else None,
        }

    def list_templates(
        self, page: int = 1, page_size: int = 20, project_id: str | None = None
    ) -> dict[str, Any]:
        self._ensure_seed_templates()
        with self.session_factory() as session:
            statement = (
                select(ReportTemplateRow)
                .where(ReportTemplateRow.status != "archived")
                .order_by(ReportTemplateRow.updated_at.desc())
            )
            if project_id:
                statement = statement.where(
                    (ReportTemplateRow.project_id == project_id)
                    | (ReportTemplateRow.project_id.is_(None))
                )
            rows = session.scalars(statement).all()
            values = [
                self._template_summary(
                    row, session.get(ReportTemplateVersionRow, self._version_id(row))
                )
                for row in rows
            ]
        start = (page - 1) * page_size
        return {
            "items": values[start : start + page_size],
            "total": len(values),
            "page": page,
            "page_size": page_size,
        }

    def get_template(self, template_id: str) -> dict[str, Any]:
        self._ensure_seed_templates()
        with self.session_factory() as session:
            row = session.get(ReportTemplateRow, template_id)
            if row is None or row.status == "archived":
                raise ReportAgentError("report template not found", code="template_not_found")
            return self._template_detail(session, row)

    def create_template(
        self, request: ReportTemplateCreateRequest, *, user_id: str = "system"
    ) -> dict[str, Any]:
        try:
            self.report_types.get(request.report_type)
        except KeyError as exc:
            raise ReportAgentError(str(exc), code="unknown_report_type") from exc

        template_id = f"template_{uuid4().hex}"
        definition = self._request_definition(
            template_id=template_id,
            report_type=request.report_type,
            version=1,
            definition_data=request.definition,
        )
        now = datetime.now(UTC)
        with self.session_factory() as session:
            row = ReportTemplateRow(
                id=template_id,
                project_id=request.project_id,
                organization_id=request.organization_id,
                name=request.name,
                report_type=request.report_type,
                description=request.description,
                scope_type=request.scope_type,
                current_version=1,
                status=request.status,
                created_by=user_id,
                created_at=now,
                updated_at=now,
            )
            version = ReportTemplateVersionRow(
                id=f"{template_id}_v1",
                template_id=template_id,
                version=1,
                definition_json=definition.model_dump(mode="json"),
                style_snapshot_json=request.style_snapshot,
                created_by=user_id,
                created_at=now,
                published=request.status == "published",
            )
            session.add_all([row, version])
            session.commit()
            return self._template_detail(session, row)

    def update_template(
        self,
        template_id: str,
        request: ReportTemplateUpdateRequest,
        *,
        user_id: str = "system",
    ) -> dict[str, Any]:
        self._ensure_seed_templates()
        with self.session_factory() as session:
            row = session.get(ReportTemplateRow, template_id)
            if row is None or row.status == "archived":
                raise ReportAgentError("report template not found", code="template_not_found")
            current_version = session.scalar(
                select(ReportTemplateVersionRow).where(
                    ReportTemplateVersionRow.template_id == template_id,
                    ReportTemplateVersionRow.version == row.current_version,
                )
            )
            if current_version is None:
                raise ReportAgentError(
                    "report template version not found", code="template_version_not_found"
                )
            values = request.model_dump(exclude_unset=True)
            for field in (
                "name",
                "description",
                "project_id",
                "organization_id",
                "scope_type",
                "status",
            ):
                if field in values:
                    setattr(row, field, values[field])

            if "definition" in values or "style_snapshot" in values:
                next_version_number = row.current_version + 1
                definition = self._request_definition(
                    template_id=template_id,
                    report_type=row.report_type,
                    version=next_version_number,
                    definition_data=values.get("definition")
                    if "definition" in values
                    else current_version.definition_json,
                )
                version = ReportTemplateVersionRow(
                    id=f"{template_id}_v{next_version_number}",
                    template_id=template_id,
                    version=next_version_number,
                    definition_json=definition.model_dump(mode="json"),
                    style_snapshot_json=values.get("style_snapshot")
                    if "style_snapshot" in values
                    else current_version.style_snapshot_json,
                    created_by=user_id,
                    created_at=datetime.now(UTC),
                    published=values.get("status", row.status) == "published",
                )
                session.add(version)
                row.current_version = next_version_number
            row.updated_at = datetime.now(UTC)
            session.commit()
            return self._template_detail(session, row)

    def copy_template(self, template_id: str, *, user_id: str = "system") -> dict[str, Any]:
        source = self.get_template(template_id)
        new_id = f"template_{uuid4().hex}"
        source_template = source["template"]
        source_version = source["version"]
        definition = self._request_definition(
            template_id=new_id,
            report_type=source_template["reportType"],
            version=1,
            definition_data=source_version["definition"],
        )
        now = datetime.now(UTC)
        with self.session_factory() as session:
            row = ReportTemplateRow(
                id=new_id,
                project_id=source_template.get("projectId"),
                organization_id=source_template.get("organizationId"),
                name=f"{source_template['name']}（副本）",
                report_type=source_template["reportType"],
                description=source_template.get("description", ""),
                scope_type=source_template.get("scopeType", "project"),
                current_version=1,
                status="draft",
                created_by=user_id,
                created_at=now,
                updated_at=now,
            )
            version = ReportTemplateVersionRow(
                id=f"{new_id}_v1",
                template_id=new_id,
                version=1,
                definition_json=definition.model_dump(mode="json"),
                style_snapshot_json=source_version.get("style_snapshot", {}),
                created_by=user_id,
                created_at=now,
                published=False,
            )
            session.add_all([row, version])
            session.commit()
            return self._template_detail(session, row)

    def archive_template(self, template_id: str, *, user_id: str = "system") -> dict[str, Any]:
        self._ensure_seed_templates()
        with self.session_factory() as session:
            row = session.get(ReportTemplateRow, template_id)
            if row is None:
                raise ReportAgentError("report template not found", code="template_not_found")
            row.status = "archived"
            row.updated_at = datetime.now(UTC)
            session.commit()
            return {"id": row.id, "status": row.status, "updated_at": row.updated_at.isoformat()}

    def _ensure_seed_templates(self) -> None:
        """Materialize approved built-in templates into the existing DB catalog."""
        now = datetime.now(UTC)
        changed = False
        with self.session_factory() as session:
            for definition in self.templates.list():
                row = session.get(ReportTemplateRow, definition.template_id)
                if row is None:
                    report_type = self.report_types.get(definition.report_type)
                    row = ReportTemplateRow(
                        id=definition.template_id,
                        name=report_type.name,
                        report_type=definition.report_type,
                        description=report_type.description,
                        scope_type="system",
                        current_version=definition.version,
                        status="published",
                        created_by="system",
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(row)
                    changed = True
                version = session.scalar(
                    select(ReportTemplateVersionRow).where(
                        ReportTemplateVersionRow.template_id == definition.template_id,
                        ReportTemplateVersionRow.version == definition.version,
                    )
                )
                if version is None:
                    session.add(
                        ReportTemplateVersionRow(
                            id=f"{definition.template_id}_v{definition.version}",
                            template_id=definition.template_id,
                            version=definition.version,
                            definition_json=definition.model_dump(mode="json"),
                            style_snapshot_json={},
                            created_by="system",
                            created_at=now,
                            published=True,
                        )
                    )
                    changed = True
            if changed:
                session.commit()

    @staticmethod
    def _version_id(row: ReportTemplateRow) -> str:
        return f"{row.id}_v{row.current_version}"

    def _template_summary(
        self, row: ReportTemplateRow, version: ReportTemplateVersionRow | None
    ) -> dict[str, Any]:
        report_type = self.report_types.get(row.report_type)
        definition = version.definition_json if version is not None else {}
        return {
            "id": row.id,
            "name": row.name,
            "type": report_type.name,
            "report_type": row.report_type,
            "chapters": len(definition.get("section_schema", [])),
            "updated_at": row.updated_at.isoformat(),
            "creator": row.created_by,
            "status": {
                "published": "已发布",
                "draft": "草稿",
                "archived": "已归档",
            }.get(row.status, row.status),
            "color": "#4f8df7",
            "project_id": row.project_id,
        }

    def _template_detail(self, session, row: ReportTemplateRow) -> dict[str, Any]:
        version = session.scalar(
            select(ReportTemplateVersionRow).where(
                ReportTemplateVersionRow.template_id == row.id,
                ReportTemplateVersionRow.version == row.current_version,
            )
        )
        if version is None:
            raise ReportAgentError(
                "report template version not found", code="template_version_not_found"
            )
        return {
            "template": {
                "id": row.id,
                "projectId": row.project_id,
                "organizationId": row.organization_id,
                "name": row.name,
                "reportType": row.report_type,
                "description": row.description,
                "scopeType": row.scope_type,
                "currentVersion": row.current_version,
                "status": row.status,
                "createdBy": row.created_by,
                "createdAt": row.created_at.isoformat(),
                "updatedAt": row.updated_at.isoformat(),
            },
            "version": {
                "id": version.id,
                "templateId": version.template_id,
                "version": version.version,
                "sourceFileId": version.source_file_id,
                "definition": version.definition_json,
                "styleSnapshot": version.style_snapshot_json,
                "createdBy": version.created_by,
                "createdAt": version.created_at.isoformat(),
                "published": version.published,
            },
        }

    def _request_definition(
        self,
        *,
        template_id: str,
        report_type: str,
        version: int,
        definition_data: dict[str, Any] | None,
    ) -> Any:
        if definition_data is None:
            candidates = self.templates.list(report_type)
            if candidates:
                definition = candidates[0].model_copy(
                    update={"template_id": template_id, "version": version}
                )
            else:
                definition = ReportTemplateDefinition(
                    template_id=template_id,
                    version=version,
                    report_type=report_type,
                )
            return definition
        values = dict(definition_data)
        values["template_id"] = template_id
        values["version"] = version
        values["report_type"] = report_type
        try:
            return ReportTemplateDefinition.model_validate(values)
        except Exception as exc:  # noqa: BLE001 - return a controlled API error
            raise ReportAgentError(
                f"invalid report template definition: {exc}",
                code="template_definition_invalid",
            ) from exc

    def _catalog(self, report_type: str) -> list[TemplateCatalogItem]:
        self._ensure_seed_templates()
        with self.session_factory() as session:
            rows = session.scalars(
                select(ReportTemplateRow)
                .where(
                    ReportTemplateRow.report_type == report_type,
                    ReportTemplateRow.status != "archived",
                )
                .order_by(ReportTemplateRow.updated_at.desc())
            ).all()
            persisted: list[TemplateCatalogItem] = []
            for row in rows:
                version = session.scalar(
                    select(ReportTemplateVersionRow).where(
                        ReportTemplateVersionRow.template_id == row.id,
                        ReportTemplateVersionRow.version == row.current_version,
                    )
                )
                if version is None:
                    continue
                try:
                    definition = ReportTemplateDefinition.model_validate(version.definition_json)
                except Exception:
                    continue
                persisted.append(
                    TemplateCatalogItem(
                        template=ReportTemplate(
                            id=row.id,
                            project_id=row.project_id,
                            organization_id=row.organization_id,
                            name=row.name,
                            report_type=row.report_type,
                            description=row.description,
                            scope_type=row.scope_type,
                            current_version=row.current_version,
                            status=row.status,
                            created_by=row.created_by,
                            created_at=row.created_at,
                            updated_at=row.updated_at,
                        ),
                        version=ReportTemplateVersion(
                            id=version.id,
                            template_id=version.template_id,
                            version=version.version,
                            source_file_id=version.source_file_id,
                            definition=definition,
                            style_snapshot=version.style_snapshot_json,
                            created_by=version.created_by,
                            created_at=version.created_at,
                            published=version.published,
                        ),
                        definition=definition,
                    )
                )
            if persisted:
                return persisted

        result: list[TemplateCatalogItem] = []
        for definition in self.templates.list(report_type):
            report_definition = self.report_types.get(report_type)
            result.append(
                TemplateCatalogItem(
                    template=ReportTemplate(
                        id=definition.template_id,
                        name=report_definition.name,
                        report_type=report_type,
                        description=report_definition.description,
                        scope_type="system",
                        current_version=definition.version,
                        status="published",
                        created_by="system",
                    ),
                    version=ReportTemplateVersion(
                        id=f"{definition.template_id}_v{definition.version}",
                        template_id=definition.template_id,
                        version=definition.version,
                        definition=definition,
                        published=True,
                    ),
                    definition=definition,
                )
            )
        return result

    @staticmethod
    def _catalog_item(item: TemplateCatalogItem | None) -> dict[str, Any] | None:
        if item is None:
            return None
        return {
            "templateId": item.template.id,
            "id": item.template.id,
            "name": item.template.name,
            "reportType": item.template.report_type,
            "version": item.version.version,
            "status": item.template.status,
            "sections": len(item.definition.section_schema),
        }
