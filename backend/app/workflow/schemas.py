from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PortType = Literal[
    "VectorLayer",
    "Point",
    "LineString",
    "Polygon",
    "AnyVector",
    "RasterLayer",
    "DEM",
    "ContinuousRaster",
    "CategoricalRaster",
    "AnyRaster",
    "Table",
    "Geometry",
    "FeatureSelection",
    "FieldName",
    "CRS",
    "Number",
    "Integer",
    "Boolean",
    "String",
    "Expression",
    "File",
    "Folder",
    "Artifact",
    "LayerStyle",
]
RiskLevel = Literal["low", "medium", "high", "critical"]
SideEffectLevel = Literal[
    "read_only", "creates_artifact", "writes_project", "destructive", "external"
]
ResourceClass = Literal["cpu_light", "cpu_heavy", "memory_heavy", "io_heavy", "qgis_required"]
WorkflowSourceType = Literal["manual", "ai_generated", "template", "imported"]
WorkflowNodeType = Literal["tool", "subworkflow", "data"]
WorkflowStatus = Literal["draft", "validated", "published", "archived"]
NodeStatus = Literal[
    "pending",
    "ready",
    "queued",
    "running",
    "waiting_user",
    "completed",
    "failed",
    "skipped",
    "cancelled",
    "interrupted",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class NodePosition(StrictModel):
    x: float = 0
    y: float = 0


class RetryPolicy(StrictModel):
    max_attempts: int = Field(default=1, ge=1, le=5)
    backoff_seconds: list[float] = Field(default_factory=list)
    retryable_errors: list[str] = Field(default_factory=list)


class NodeInputBinding(StrictModel):
    """A direct value or an explicit reference to an upstream port/artifact."""

    value: Any = None
    source_node_id: str | None = None
    source_port: str | None = None
    artifact_id: str | None = None
    layer_id: str | None = None

    @model_validator(mode="before")
    @classmethod
    def wrap_literal(cls, value: Any) -> Any:
        if isinstance(value, dict):
            return value
        return {"value": value}

    @model_validator(mode="after")
    def validate_reference(self) -> NodeInputBinding:
        if self.source_node_id and not self.source_port:
            raise ValueError("source_port is required when source_node_id is set")
        return self

    @property
    def is_reference(self) -> bool:
        return bool(self.source_node_id or self.artifact_id or self.layer_id)


class ToolPort(StrictModel):
    name: str = Field(min_length=1)
    data_type: PortType
    required: bool = True
    geometry_types: list[str] = Field(default_factory=list)
    raster_types: list[str] = Field(default_factory=list)
    multiple: bool = False
    description: str = ""


class WorkflowInput(StrictModel):
    name: str = Field(min_length=1)
    data_type: PortType
    required: bool = True
    default: Any = None
    description: str = ""
    layer: LayerDescriptor | None = None


class WorkflowOutput(StrictModel):
    name: str = Field(min_length=1, max_length=128)
    data_type: PortType
    source_node_id: str
    source_port: str
    required: bool = True


class WorkflowNode(StrictModel):
    id: str = Field(min_length=1, max_length=64)
    node_type: WorkflowNodeType = "tool"
    tool_name: str = Field(min_length=1, max_length=128)
    tool_version: str = "v1"
    workflow_id: str | None = Field(default=None, max_length=64)
    workflow_version: int | None = Field(default=None, ge=1)
    label: str = ""
    position: NodePosition | None = None
    inputs: dict[str, NodeInputBinding] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)
    # First-class project data input.  The reference is intentionally
    # metadata-only; physical storage is always resolved by governance on the
    # server/worker side.
    data_ref: dict[str, Any] = Field(default_factory=dict)
    output_aliases: dict[str, str] = Field(default_factory=dict)
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy)
    continue_on_error: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkflowEdge(StrictModel):
    id: str = Field(min_length=1, max_length=64)
    source_node_id: str
    source_port: str
    target_node_id: str
    target_port: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkflowDefinition(StrictModel):
    workflow_id: str = Field(min_length=1, max_length=64)
    version: int = Field(default=1, ge=1)
    name: str = Field(min_length=1, max_length=255)
    description: str = ""
    project_id: str = Field(min_length=1, max_length=64)
    inputs: list[WorkflowInput] = Field(default_factory=list)
    nodes: list[WorkflowNode] = Field(min_length=1)
    edges: list[WorkflowEdge] = Field(default_factory=list)
    outputs: list[WorkflowOutput] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_by: str = "system"
    source_type: WorkflowSourceType = "manual"


class LayerDescriptor(StrictModel):
    id: str
    project_id: str
    name: str = ""
    layer_type: Literal["vector", "raster", "table", "file"]
    geometry_type: str | None = None
    crs: str | None = None
    format: str | None = None
    storage_uri: str | None = None
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    feature_count: int | None = Field(default=None, ge=0)
    raster: RasterMetadata | None = None
    fields: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class RasterMetadata(StrictModel):
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    band_count: int = Field(default=1, gt=0)
    dtype: str
    nodata: float | int | None = None
    resolution_x: float = Field(gt=0)
    resolution_y: float = Field(gt=0)
    crs: str | None = None
    transform: list[float] | None = None
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)


class GISToolDefinition(StrictModel):
    name: str = Field(min_length=1, max_length=128)
    version: str = "v1"
    label: str
    description: str
    category: str
    # A catalog alias may expose a business-facing name while reusing a
    # deployed GIS adapter. Keeping this explicit prevents a label from
    # silently changing the executable semantics of a node.
    runtime_tool_name: str | None = None
    # Provider metadata is part of the durable algorithm contract. It lets
    # the catalog distinguish Python implementations from QGIS/GDAL/GRASS
    # adapters without changing the workflow node shape.
    provider: str = "builtin"
    source_algorithm_id: str | None = None
    provider_version: str | None = None
    license: str | None = None
    documentation_url: str | None = None
    execution_queue: str = "gis.default"
    aliases: list[str] = Field(default_factory=list)
    scenario_tags: list[str] = Field(default_factory=list)
    # Stable presentation taxonomy; scenario_tags remain free-form planning
    # metadata and are not used as a UI hierarchy.
    catalog_domain: str = "空间分析"
    catalog_subcategory: str = "通用"
    input_ports: list[ToolPort] = Field(default_factory=list)
    output_ports: list[ToolPort] = Field(default_factory=list)
    parameter_schema: dict[str, Any] = Field(default_factory=dict)
    supported_geometry_types: list[str] = Field(default_factory=list)
    supported_crs_modes: list[str] = Field(default_factory=list)
    execution_backend: str
    risk_level: RiskLevel = "low"
    side_effect_level: SideEffectLevel = "creates_artifact"
    idempotent: bool = True
    estimated_cost_class: str = "cpu_light"
    resource_class: ResourceClass = "cpu_light"
    required_permissions: list[str] = Field(default_factory=list)
    handler: str
    enabled: bool = True
    tags: list[str] = Field(default_factory=list)


class ArtifactRef(StrictModel):
    id: str
    artifact_type: str
    format: str
    storage_uri: str
    layer_id: str | None = None
    crs: str | None = None
    geometry_type: str | None = None
    bbox: list[float] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ToolExecutionResult(StrictModel):
    success: bool = True
    outputs: dict[str, ArtifactRef] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)


class ValidationIssue(StrictModel):
    code: str
    message: str
    severity: Literal["error", "warning", "info"] = "error"
    node_id: str | None = None
    port: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ValidationResult(StrictModel):
    valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    ordered_node_ids: list[str] = Field(default_factory=list)
    requires_confirmation: bool = False

    @property
    def errors(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "error"]


class ExecutionEvent(StrictModel):
    event_type: str
    data: dict[str, Any] = Field(default_factory=dict)
    sequence: int | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
