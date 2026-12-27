from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class UnknownAgentError(ValueError):
    """Raised when a Mission references an agent outside the code allowlist."""


class ModelPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    primary_model: str
    fallback_model: str | None = None
    max_tokens: int = Field(default=2048, ge=1, le=32768)
    temperature_policy: str = "deterministic"
    structured_output_schema: dict[str, Any] = Field(default_factory=dict)


class AgentPolicy(BaseModel):
    """Code-controlled capability and budget policy for one specialized Agent."""

    model_config = ConfigDict(frozen=True)

    agent_id: str
    description: str
    enabled: bool = True
    allowed_capabilities: frozenset[str] = frozenset()
    allowed_tool_ids: tuple[str, ...] = ()
    allowed_tool_tags: frozenset[str] = frozenset()
    model_policy: ModelPolicy
    max_tool_calls: int = Field(default=10, ge=0)
    max_retries: int = Field(default=1, ge=0)
    max_duration_seconds: int = Field(default=300, ge=1)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)

    def allows_tool(self, tool_id: str, *, tags: set[str] | None = None) -> bool:
        """Match only explicit IDs or code-controlled prefix patterns."""

        explicit = tool_id in self.allowed_tool_ids
        patterns = any(
            candidate.endswith("*") and tool_id.startswith(candidate[:-1])
            for candidate in self.allowed_tool_ids
        )
        tag_match = bool(tags and self.allowed_tool_tags.intersection(tags))
        return explicit or patterns or tag_match


@dataclass(frozen=True)
class _AgentSpec:
    agent_id: str
    description: str
    capabilities: frozenset[str]
    tool_ids: tuple[str, ...]
    tool_tags: frozenset[str]
    max_tool_calls: int
    max_retries: int
    max_duration_seconds: int
    output_schema: dict[str, Any]


class AgentRegistry:
    """Single code/config allowlist shared by Mission planning and execution."""

    def __init__(self, policies: list[AgentPolicy]) -> None:
        self._policies = {policy.agent_id: policy for policy in policies}
        if len(self._policies) != len(policies):
            raise ValueError("duplicate agent policy")

    @classmethod
    def default(cls) -> AgentRegistry:
        result_schema = {
            "type": "object",
            "required": ["facts", "evidence_refs", "artifact_refs", "missing_information"],
        }
        specs = (
            _AgentSpec(
                "data_agent",
                "Resolve structured project data through data.query.",
                frozenset({"data.query", "project.metadata"}),
                ("data.query", "data.layer.search"),
                frozenset({"data", "readonly"}),
                8,
                1,
                180,
                result_schema,
            ),
            _AgentSpec(
                "knowledge_agent",
                "Resolve traceable project knowledge through rag.search.",
                frozenset({"rag.search", "citation"}),
                ("rag.search",),
                frozenset({"rag", "readonly"}),
                8,
                1,
                180,
                result_schema,
            ),
            _AgentSpec(
                "gis_agent",
                "Delegate spatial analysis to the existing Workflow Runtime.",
                frozenset({"workflow.search", "workflow.generate", "workflow.execute"}),
                ("workflow.search", "workflow.generate", "workflow.execute"),
                frozenset({"workflow", "gis"}),
                6,
                1,
                900,
                result_schema,
            ),
            _AgentSpec(
                "mcp_agent",
                "Select reviewed MCP bindings through the existing Tool Registry.",
                frozenset({"mcp.read", "mcp.write", "external_evidence"}),
                ("mcp.*",),
                frozenset({"mcp", "external"}),
                6,
                1,
                300,
                result_schema,
            ),
            _AgentSpec(
                "report_agent",
                "Adapt Mission evidence to the existing Report Runtime.",
                frozenset({"report.plan", "report.generate", "report.export"}),
                (
                    "report.search_template",
                    "report.plan",
                    "report.generate",
                    "report.resume",
                    "report.export",
                ),
                frozenset({"report"}),
                5,
                1,
                1200,
                result_schema,
            ),
            _AgentSpec(
                "review_agent",
                "Review goal coverage and evidence without changing data or approvals.",
                frozenset({"review", "evidence.review"}),
                (),
                frozenset({"review"}),
                3,
                0,
                180,
                {
                    "type": "object",
                    "required": ["missing_information", "conflicts", "warnings"],
                },
            ),
        )
        return cls(
            [
                AgentPolicy(
                    agent_id=spec.agent_id,
                    description=spec.description,
                    allowed_capabilities=spec.capabilities,
                    allowed_tool_ids=spec.tool_ids,
                    allowed_tool_tags=spec.tool_tags,
                    model_policy=ModelPolicy(
                        primary_model="gateway.default",
                        fallback_model="gateway.fallback",
                        max_tokens=2048,
                        temperature_policy="deterministic_structured",
                        structured_output_schema=spec.output_schema,
                    ),
                    max_tool_calls=spec.max_tool_calls,
                    max_retries=spec.max_retries,
                    max_duration_seconds=spec.max_duration_seconds,
                    input_schema={"type": "object", "required": ["goal", "input_refs"]},
                    output_schema=spec.output_schema,
                )
                for spec in specs
            ]
        )

    def ids(self) -> set[str]:
        return set(self._policies)

    def list(self) -> list[AgentPolicy]:
        return [self._policies[key] for key in sorted(self._policies)]

    def get(self, agent_id: str) -> AgentPolicy:
        policy = self._policies.get(agent_id)
        if policy is None or not policy.enabled:
            raise UnknownAgentError(f"agent is not allowlisted or enabled: {agent_id}")
        return policy

    def allows_tool(self, agent_id: str, tool_id: str, *, tags: set[str] | None = None) -> bool:
        return self.get(agent_id).allows_tool(tool_id, tags=tags)
