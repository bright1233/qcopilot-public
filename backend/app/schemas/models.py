from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.auth import PASSWORD_MIN_LENGTH
from app.core.response import PageData


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    description: str
    status: str
    updated_at: str
    type: str = "找矿预测"
    member_count: int = 0
    color: str = "#2f80ed"
    bbox: list[float] | None = None


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str = Field(default="", max_length=10_000)
    type: str = Field(default="找矿预测", min_length=1, max_length=64)
    color: str = Field(default="#2f80ed", pattern=r"^#[0-9a-fA-F]{6}$")


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    type: str | None = Field(default=None, min_length=1, max_length=64)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    status: Literal["active", "archived"] | None = None


class ProjectArchiveRead(BaseModel):
    id: str
    status: Literal["archived"]
    updated_at: str


class ProjectListData(PageData[ProjectRead]):
    pass


class ProjectMemberRead(BaseModel):
    user_id: str
    name: str
    email: str
    role: str


class ProjectMembersData(PageData[ProjectMemberRead]):
    pass


class ProjectMemberUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=64)
    role: Literal["viewer", "editor", "owner"] = "viewer"


class LayerRead(BaseModel):
    id: str
    name: str
    type: str
    geometry_type: str | None = None
    visible: bool = True
    opacity: float = 1.0
    source: str = "mock"
    category: str | None = None
    is_ai: bool = False
    feature_endpoint: str | None = None
    feature_key: str | None = None
    raster_endpoint: str | None = None
    style_key: str = "generic"
    style_config: dict[str, Any] = Field(default_factory=dict)
    legend_config: dict[str, Any] = Field(default_factory=dict)
    feature_total: int | None = Field(default=None, ge=0)
    data_status: str = "unknown"
    source_ref: str | None = None
    raster_statistics: dict[str, Any] | None = None
    color_ramp: str | None = None
    source_crs: str | None = None
    # Provenance and availability are explicit so the map cannot silently
    # present demo data or a degraded service as a real, healthy layer.
    project_id: str | None = None
    source_type: str | None = None
    source_description: str | None = None
    bounds: list[float] | None = None
    status: str = "unknown"
    degraded: bool = False
    degraded_reason: str | None = None
    elevation_status: Literal["available", "unconfigured", "unavailable"] = "unconfigured"
    # Optional externally published map service.  The URL and parameters are
    # governed by the project layer metadata; clients never submit them while
    # rendering a layer.
    service_type: Literal["wms", "wmts", "xyz", "vector_tile"] | None = None
    service_url: str | None = None
    service_layers: str | None = None
    service_params: dict[str, Any] = Field(default_factory=dict)
    service_matrix_set: str | None = None
    service_format: str | None = None
    service_style: str | None = None


class LayerUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visible: bool | None = None
    opacity: float | None = Field(default=None, ge=0, le=1)


class LayerGroupRead(BaseModel):
    id: str
    name: str
    children: list[LayerRead] = Field(default_factory=list)


class LayerTreeRead(BaseModel):
    groups: list[LayerGroupRead] = Field(default_factory=list)


class DataAssetRead(BaseModel):
    id: str
    name: str
    type: str
    source: str
    project: str
    project_id: str | None = None
    crs: str = "—"
    updated_at: str
    owner: str = "admin"
    status: str
    tags: list[str] = Field(default_factory=list)
    size: str = "—"
    filename: str | None = None
    content_type: str | None = None
    size_bytes: int = 0
    checksum: str | None = None
    storage_uri: str | None = None
    preview_available: bool = False
    is_demo: bool = False
    seed_version: str | None = None
    source_type: str | None = None
    source_description: str | None = None
    degraded: bool = False
    degraded_reason: str | None = None


class DataAssetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    type: str = Field(min_length=1, max_length=64)
    source: str = Field(min_length=1, max_length=255)
    project_id: str = Field(min_length=1, max_length=64)
    crs: str = Field(default="—", max_length=64)
    tags: list[str] = Field(default_factory=list, max_length=50)


class DataAssetUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    type: str | None = Field(default=None, min_length=1, max_length=64)
    source: str | None = Field(default=None, min_length=1, max_length=255)
    project_id: str | None = Field(default=None, min_length=1, max_length=64)
    crs: str | None = Field(default=None, max_length=64)
    tags: list[str] | None = Field(default=None, max_length=50)
    status: Literal["published", "reviewing", "running", "disabled", "uploaded"] | None = None


class DataPreviewRead(BaseModel):
    available: bool
    kind: str
    filename: str | None = None
    content_type: str | None = None
    size_bytes: int = 0
    checksum: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    text: str | None = None
    download_url: str | None = None
    message: str | None = None


class DataListData(PageData[DataAssetRead]):
    pass


class DataSummaryRead(BaseModel):
    total: int
    vector: int
    raster: int
    files: int
    services: int


class KnowledgeBaseRead(BaseModel):
    id: str
    project_id: str | None = None
    provider: str = "internal"
    permission: str = "only_me"
    maintainer_id: str | None = None
    indexing_technique: str | None = None
    doc_form: str | None = None
    data_source_type: str | None = None
    pipeline_id: str | None = None
    icon_info: dict[str, Any] = Field(default_factory=dict)
    summary_index_setting: dict[str, Any] = Field(default_factory=dict)
    built_in_field_enabled: bool = False
    name: str
    description: str
    documents: int = 0
    chunks: int = 0
    embedding_model: str = "text-embedding-v4"
    embedding_provider: str | None = None
    embedding_dimension: int | None = None
    index_version: str | None = None
    rerank_provider: str | None = None
    rerank_model: str | None = None
    degraded: bool = False
    degraded_reason: str | None = None
    updated_at: str
    status: str
    storage: str = "—"
    created_at: str | None = None
    retrieval_config: dict[str, Any] = Field(default_factory=dict)
    chunk_config: dict[str, Any] = Field(default_factory=dict)
    pipeline_config: dict[str, Any] = Field(default_factory=dict)


class KnowledgeListData(PageData[KnowledgeBaseRead]):
    pass


class KnowledgeDocumentRead(BaseModel):
    id: str
    name: str
    type: str
    status: str
    pages: str
    uploaded_at: str
    position: int = 1
    batch_id: str | None = None
    word_count: int = 0
    token_count: int = 0
    hit_count: int = 0
    chunk_count: int = 0
    indexing_status: str = "uploaded"
    display_status: str | None = None
    enabled: bool = True
    archived: bool = False
    is_paused: bool = False
    data_source_type: str = "file"
    data_source_info: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class KnowledgeDocumentsData(PageData[KnowledgeDocumentRead]):
    pass


class WorkflowRead(BaseModel):
    id: str
    project_id: str = Field(min_length=1, max_length=64)
    name: str
    description: str
    category: str
    node_count: int = 0
    updated_at: str
    creator: str
    owner_id: str | None = None
    visibility: str = "private"
    is_template: bool = False
    status: str
    version: int = 1
    nodes: list[dict[str, Any]] = Field(default_factory=list)
    edges: list[dict[str, Any]] = Field(default_factory=list)
    inputs: list[dict[str, Any]] = Field(default_factory=list)
    outputs: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    source_type: str | None = None
    is_demo: bool = False
    seed_version: str | None = None


class WorkflowListData(PageData[WorkflowRead]):
    pass


class ExecuteWorkflowRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)
    parameters: dict[str, Any] = Field(default_factory=dict)


class ReportRead(BaseModel):
    id: str
    report_id: str | None = None
    run_id: str | None = None
    artifact_id: str | None = None
    artifact_refs: list[dict[str, Any]] = Field(default_factory=list)
    name: str
    template: str
    status: str
    progress: int
    created_at: str
    project: str


class ReportListData(PageData[ReportRead]):
    pass


class ReportTemplateRead(BaseModel):
    id: str
    name: str
    type: str
    chapters: int
    updated_at: str
    creator: str
    status: str
    color: str


class ReportTemplatesData(PageData[ReportTemplateRead]):
    pass


class McpToolRead(BaseModel):
    id: str
    name: str
    description: str
    type: str
    enabled: bool
    risk: str


class McpServerRead(BaseModel):
    id: str
    name: str
    icon: str
    connection_type: str
    address: str
    status: str
    tools: int
    resources: int
    updated_at: str
    description: str
    tools_list: list[McpToolRead] = Field(default_factory=list)


class McpServersData(PageData[McpServerRead]):
    pass


class McpToolsData(PageData[McpToolRead]):
    pass


class TaskRead(BaseModel):
    id: str
    project_id: str
    conversation_id: str | None = None
    type: str
    status: Literal[
        "pending",
        "routing",
        "planning",
        "waiting_user",
        "running",
        "synthesizing",
        "completed",
        "failed",
        "cancelled",
        "timed_out",
    ]
    progress: float = 0
    message: str | None = None
    started_at: str | None = None
    completed_at: str | None = None


class TaskListData(PageData[TaskRead]):
    pass


class ConversationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=255)
    status: Literal["active", "archived"] | None = None
    pinned: bool | None = None


class TaskConfirmRequest(BaseModel):
    approved: bool | None = None
    confirmation_id: str | None = None
    decision: Literal["approve", "reject"] | None = None
    comment: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)


class ChatRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=64)
    conversation_id: str | None = None
    # The product exposes five explicit assistant modes.  ``auto`` and
    # ``mcp`` remain accepted for one compatibility window so persisted tasks
    # and older clients can be replayed while the UI migrates to the new
    # selector.
    mode: Literal["chat", "query", "rag", "workflow", "report", "auto", "mcp"] = "chat"
    message: str = Field(min_length=1)
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    selected_layer_ids: list[str] = Field(default_factory=list)
    client_context: dict[str, Any] = Field(default_factory=dict)


class UserRead(BaseModel):
    id: str
    name: str
    email: str
    role: str
    status: str
    last_login: str


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=255)
    role: str = Field(min_length=1, max_length=120)
    status: Literal["enabled", "disabled"] = "enabled"
    project_ids: list[str] = Field(default_factory=list, max_length=200)
    project_role: Literal["viewer", "editor", "owner"] = "viewer"
    initial_password: str | None = Field(
        default=None, min_length=PASSWORD_MIN_LENGTH, max_length=256
    )


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    email: str | None = Field(default=None, min_length=3, max_length=255)
    role: str | None = Field(default=None, min_length=1, max_length=120)
    status: Literal["enabled", "disabled"] | None = None


class UserPasswordResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delivery: Literal["email", "admin_generated"] = "email"


class AuthUserRead(BaseModel):
    id: str
    name: str
    email: str
    role: str
    status: str
    permissions: list[str] = Field(default_factory=list)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    identifier: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=256)
    remember: bool = True


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: AuthUserRead


class RefreshTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(min_length=20, max_length=256)


class LogoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str | None = Field(default=None, min_length=20, max_length=256)


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=256)


class PasswordResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=64)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=256)


class UsersData(PageData[UserRead]):
    pass


class RoleRead(BaseModel):
    id: str
    name: str
    description: str
    users: int
    permissions: list[str] = Field(default_factory=list)


class RoleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2_000)
    permissions: list[str] = Field(default_factory=list, max_length=100)


class RoleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2_000)
    permissions: list[str] | None = Field(default=None, max_length=100)


class RolesData(PageData[RoleRead]):
    pass


MemoryType = Literal["working", "session", "long_term"]
MemoryCategory = Literal["fact", "entity", "preference", "reflection"]
MemoryStatus = Literal["active", "corrected", "deleted"]


class MemoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    session_id: str | None = None
    user_id: str
    memory_type: MemoryType
    category: MemoryCategory
    content: str
    source_refs: list[str] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0, le=1)
    version: int = Field(ge=1)
    status: MemoryStatus
    scope_type: Literal["user", "project", "organization"] = "user"
    visibility: Literal["private", "project", "organization"] = "private"
    memory_key: str | None = None
    normalized_content: str | None = None
    source_type: str | None = None
    source_id: str | None = None
    source_version: str | None = None
    confidence_reason: str | None = None
    sensitivity: Literal["normal", "personal", "secret"] = "normal"
    expires_at: str = ""
    last_confirmed_at: str = ""
    supersedes_id: str | None = None
    dedupe_hash: str | None = None
    policy_version: str = "memory-policy-v1"
    embedding_status: str = "disabled"
    embedding_model: str | None = None
    embedding_dimension: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    updated_at: str


class MemoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=64)
    session_id: str | None = Field(default=None, max_length=128)
    memory_type: MemoryType
    category: MemoryCategory
    content: str = Field(min_length=1, max_length=20_000)
    source_refs: list[str] = Field(default_factory=list, max_length=50)
    confidence: float | None = Field(default=None, ge=0, le=1)
    scope_type: Literal["user", "project"] = "user"
    visibility: Literal["private", "project"] = "private"
    memory_key: str | None = Field(default=None, max_length=160)
    source_type: str | None = Field(default=None, max_length=64)
    source_id: str | None = Field(default=None, max_length=128)
    source_version: str | None = Field(default=None, max_length=128)
    confidence_reason: str | None = Field(default=None, max_length=500)
    sensitivity: Literal["normal", "personal", "secret"] = "normal"
    expires_at: datetime | None = None
    supersedes_id: str | None = Field(default=None, max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class MemoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str | None = Field(default=None, min_length=1, max_length=20_000)
    category: MemoryCategory | None = None
    memory_type: MemoryType | None = None
    source_refs: list[str] | None = Field(default=None, max_length=50)
    confidence: float | None = Field(default=None, ge=0, le=1)
    status: Literal["active", "corrected"] | None = None
    scope_type: Literal["user", "project"] | None = None
    visibility: Literal["private", "project"] | None = None
    memory_key: str | None = Field(default=None, max_length=160)
    sensitivity: Literal["normal", "personal", "secret"] | None = None
    expires_at: datetime | None = None
    metadata: dict[str, Any] | None = None


class MemoryRecallRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=64)
    conversation_id: str | None = Field(default=None, max_length=128)
    query: str = Field(min_length=1, max_length=2_000)
    memory_type: MemoryType | None = None
    category: MemoryCategory | None = None
    limit: int = Field(default=10, ge=1, le=50)


class MemoryListData(PageData[MemoryRead]):
    pass


class MemoryRecallData(BaseModel):
    items: list[MemoryRead]
    total: int
    query: str


class MemorySnapshot(BaseModel):
    session_id: str
    project_id: str
    working: list[MemoryRead] = Field(default_factory=list)
    session: list[MemoryRead] = Field(default_factory=list)
    long_term: list[MemoryRead] = Field(default_factory=list)
    generated_at: str


class MemoryCandidateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    conversation_id: str | None = None
    task_id: str | None = None
    user_id: str
    memory_key: str
    content: str
    suggested_scope: Literal["user", "project", "organization"]
    suggested_visibility: Literal["private", "project", "organization"]
    category: MemoryCategory
    evidence_refs: list[str] = Field(default_factory=list)
    confidence: float | None = Field(default=None, ge=0, le=1)
    confidence_reason: str | None = None
    sensitivity: Literal["normal", "personal", "secret"]
    dedupe_hash: str
    extractor_version: str
    prompt_version: str | None = None
    status: Literal["pending", "approved", "rejected", "blocked"]
    decision_reason: str | None = None
    reviewed_by: str | None = None
    reviewed_at: str = ""
    created_at: str
    updated_at: str


class MemoryCandidateListData(PageData[MemoryCandidateRead]):
    pass


class MemoryCandidateDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: str = Field(default="", max_length=500)
    scope_type: Literal["user", "project"] | None = None
    visibility: Literal["private", "project"] | None = None


class AgentTraceRead(BaseModel):
    id: str
    trace_id: str
    request_id: str
    session_id: str | None = None
    mission_id: str | None = None
    task_id: str
    project_id: str
    parent_trace_id: str | None = None
    agent_name: str
    event_type: str
    model_provider: str | None = None
    model_name: str | None = None
    input_token_count: int | None = None
    output_token_count: int | None = None
    latency_ms: int | None = None
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    retry_count: int = 0
    status: str
    error_code: str | None = None
    cost_estimate: float | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class AgentTraceListData(PageData[AgentTraceRead]):
    completed: int = 0
    failed: int = 0
    retries: int = 0
