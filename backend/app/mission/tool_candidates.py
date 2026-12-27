from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.mission.agents import AgentRegistry
from app.tools.registry import ToolRegistry
from app.tools.schemas import ToolDefinition


class ToolCandidate(BaseModel):
    tool_id: str
    score: float = Field(ge=0)
    risk_level: str
    requires_confirmation: bool
    reason: str


class ToolCandidateResult(BaseModel):
    total_tool_count: int = Field(ge=0)
    candidate_count: int = Field(ge=0)
    selected_tool: str | None = None
    candidates: list[ToolCandidate] = Field(default_factory=list)


class ToolCandidateResolver:
    """Bounded projection of the single Tool Registry for one Agent step."""

    def __init__(self, registry: ToolRegistry, agents: AgentRegistry) -> None:
        self.registry = registry
        self.agents = agents

    def resolve(
        self,
        *,
        agent_id: str,
        query: str,
        project_id: str,
        permissions: set[str] | None = None,
        capability_tags: set[str] | None = None,
        top_n: int = 10,
    ) -> ToolCandidateResult:
        if not project_id:
            raise ValueError("Tool candidate resolution requires project scope")
        if top_n < 1 or top_n > 15:
            raise ValueError("top_n must be between 1 and 15")
        policy = self.agents.get(agent_id)
        definitions = self.registry.list(enabled_only=False)
        user_permissions = permissions or set()
        required_tags = capability_tags or set()
        candidates: list[ToolCandidate] = []
        for definition in definitions:
            if not definition.enabled:
                continue
            tags = set(definition.tags) | {definition.category}
            if not policy.allows_tool(definition.name, tags=tags):
                continue
            if definition.permissions and not set(definition.permissions).issubset(
                user_permissions
            ):
                continue
            if required_tags and not required_tags.intersection(tags):
                continue
            score = self._score(definition, query, required_tags)
            candidates.append(
                ToolCandidate(
                    tool_id=definition.name,
                    score=score,
                    risk_level=definition.risk_level,
                    requires_confirmation=(
                        definition.requires_confirmation
                        or definition.risk_level in {"high", "critical"}
                    ),
                    reason=self._reason(definition, required_tags),
                )
            )
        candidates.sort(key=lambda item: (-item.score, item.tool_id))
        selected = candidates[0].tool_id if candidates else None
        return ToolCandidateResult(
            total_tool_count=len(definitions),
            candidate_count=min(len(candidates), top_n),
            selected_tool=selected,
            candidates=candidates[:top_n],
        )

    @staticmethod
    def _tokens(value: str) -> set[str]:
        return {
            token
            for token in re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]{1,4}", value.lower())
            if token
        }

    def _score(self, definition: ToolDefinition, query: str, tags: set[str]) -> float:
        query_tokens = self._tokens(query)
        searchable = " ".join(
            [definition.name, definition.display_name, definition.description, *definition.tags]
        )
        overlap = len(query_tokens.intersection(self._tokens(searchable)))
        tag_bonus = 1.5 if tags.intersection(set(definition.tags) | {definition.category}) else 0
        risk_penalty = 0.25 if definition.risk_level in {"high", "critical"} else 0
        return float(overlap) + tag_bonus - risk_penalty

    @staticmethod
    def _reason(definition: ToolDefinition, tags: set[str]) -> str:
        scope = definition.source if definition.source != "internal" else definition.category
        confirmation = "；需要确认" if definition.requires_confirmation else ""
        tag_note = "；命中能力标签" if tags.intersection(definition.tags) else ""
        return f"{scope} 受 Agent Policy 与项目权限过滤{tag_note}{confirmation}"
