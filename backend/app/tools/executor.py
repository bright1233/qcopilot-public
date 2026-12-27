import time
from typing import Any

from pydantic import ValidationError

from app.tools.registry import ToolRegistry
from app.tools.schemas import ToolContext, ToolError, ToolResult


class ToolExecutor:
    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    async def execute(
        self,
        tool_name: str,
        params: dict[str, Any],
        context: ToolContext,
        *,
        mode: str | None = None,
        confirmed: bool = False,
    ) -> ToolResult:
        started = time.perf_counter()
        try:
            registration = self.registry.get(tool_name)
        except KeyError as exc:
            return self._error(tool_name, "TOOL_NOT_REGISTERED", str(exc), started)
        definition = registration.definition
        if not definition.enabled:
            return self._error(tool_name, "TOOL_DISABLED", "工具当前已禁用。", started)
        if not context.project_id:
            return self._error(
                tool_name,
                "MISSING_PROJECT_CONTEXT",
                "工具执行必须绑定当前项目。",
                started,
            )
        required_permissions = set(definition.permissions)
        granted_permissions = set(context.permissions)
        if (
            required_permissions
            and "*" not in granted_permissions
            and not required_permissions.issubset(granted_permissions)
        ):
            return self._error(
                tool_name,
                "TOOL_PERMISSION_DENIED",
                "当前身份没有执行该工具所需的权限。",
                started,
                {"required": sorted(required_permissions)},
            )
        if mode and definition.allowed_modes and mode not in definition.allowed_modes:
            return self._error(
                tool_name, "TOOL_MODE_FORBIDDEN", "工具不允许在当前模式执行。", started
            )
        if (
            definition.source != "mcp"
            and (definition.requires_confirmation or definition.risk_level in {"high", "critical"})
            and not confirmed
        ):
            return self._error(
                tool_name,
                "TOOL_CONFIRMATION_REQUIRED",
                "该工具需要用户确认后才能执行。",
                started,
            )
        try:
            validated = registration.input_model.model_validate(params)
        except ValidationError as exc:
            return self._error(
                tool_name,
                "TOOL_INPUT_INVALID",
                "工具输入参数不符合 Schema。",
                started,
                exc.errors(),
            )
        validated_payload = validated.model_dump(exclude_none=True)
        requested_project_id = validated_payload.get("project_id")
        if requested_project_id is not None and str(requested_project_id) != str(
            context.project_id
        ):
            return self._error(
                tool_name,
                "TOOL_PROJECT_SCOPE_DENIED",
                "工具输入的项目范围与当前执行上下文不一致。",
                started,
                {"project_id": str(requested_project_id)},
            )
        try:
            context.metadata["confirmed"] = confirmed
            context.metadata["tool_name"] = tool_name
            if definition.source == "mcp":
                context.metadata["server_id"] = definition.server_id
            data = await registration.handler(validated.model_dump(), context)
        except Exception as exc:
            code = getattr(exc, "code", "TOOL_EXECUTION_FAILED")
            message = getattr(exc, "message", "工具执行失败。")
            details = {"source": "mcp"} if definition.source == "mcp" else None
            return self._error(
                tool_name, code, message, started, details
            )
        duration_ms = round((time.perf_counter() - started) * 1000)
        return ToolResult(
            success=True,
            tool_name=tool_name,
            result_type=definition.category,
            data=data if isinstance(data, dict) else {"value": data},
            message="工具执行完成。",
            duration_ms=duration_ms,
        )

    @staticmethod
    def _error(
        tool_name: str,
        code: str,
        message: str,
        started: float,
        details: Any = None,
    ) -> ToolResult:
        return ToolResult(
            success=False,
            tool_name=tool_name,
            result_type="error",
            error=ToolError(
                code=code,
                message=message,
                retryable=code in {"TOOL_EXECUTION_FAILED", "MCP_TOOL_TIMEOUT"},
                details={"cause": details} if details is not None else {},
            ),
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
