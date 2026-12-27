from app.reporting.api_service import ReportAgentError, ReportAgentService
from app.reporting.errors import ReportAgentError as SharedReportAgentError
from app.reporting.execution_service import ReportExecutionMixin
from app.reporting.rendering_service import ReportRenderingMixin
from app.reporting.template_service import ReportTemplateOperationsMixin

EXPECTED_METHOD_OWNERS = {
    "search_templates": ReportTemplateOperationsMixin,
    "list_templates": ReportTemplateOperationsMixin,
    "create_template": ReportTemplateOperationsMixin,
    "list_reports": ReportExecutionMixin,
    "plan": ReportExecutionMixin,
    "generate": ReportExecutionMixin,
    "get_run_detail": ReportExecutionMixin,
    "export": ReportRenderingMixin,
    "download_artifact": ReportRenderingMixin,
}


def test_report_service_public_error_is_compatible() -> None:
    assert ReportAgentError is SharedReportAgentError
    assert ReportAgentService.__name__ == "ReportAgentService"


def test_report_service_facade_owns_legacy_methods() -> None:
    for method_name, owner in EXPECTED_METHOD_OWNERS.items():
        assert getattr(ReportAgentService, method_name) is getattr(owner, method_name)
    assert ReportAgentService.__init__ is not object.__init__
