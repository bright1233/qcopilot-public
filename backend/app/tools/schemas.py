from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ToolCategory = Literal["data", "gis", "rag", "workflow", "report", "mcp", "system"]
RiskLevel = Literal["low", "medium", "high", "critical"]


class ArtifactRef(BaseModel):
    type: Literal["layer", "file", "report", "workflow", "citation"]
    id: str
    name: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ToolError(BaseModel):
    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    success: bool
    tool_name: str
    result_type: str
    data: dict[str, Any] = Field(default_factory=dict)
    artifacts: list[ArtifactRef] = Field(default_factory=list)
    message: str | None = None
    error: ToolError | None = None
    duration_ms: int | None = None


class ToolDefinition(BaseModel):
    name: str
    display_name: str
    description: str
    category: ToolCategory
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    risk_level: RiskLevel = "low"
    requires_confirmation: bool = False
    allowed_modes: list[str] = Field(default_factory=list)
    enabled: bool = True
    tags: list[str] = Field(default_factory=list)
    side_effect: str = "none"
    idempotent: bool = True
    source: str = "internal"
    server_id: str | None = None
    mcp_tool_id: str | None = None
    remote_tool_name: str | None = None
    schema_fingerprint: str | None = None
    permissions: list[str] = Field(default_factory=list)
    workflow_compatible: bool = False
    is_demo: bool = False
    source_type: str = "internal"


class ToolContext(BaseModel):
    model_config = ConfigDict(extra="allow")

    user_id: str | None = None
    project_id: str | None = None
    conversation_id: str | None = None
    task_id: str
    step_id: str | None = None
    permissions: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AnyToolInput(BaseModel):
    model_config = ConfigDict(extra="allow")
