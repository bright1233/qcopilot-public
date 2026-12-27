"""Conservative first-pass memory candidate extraction.

The first release only extracts explicit user intent.  Model-based extraction
can be layered on later, but it must produce the same candidate contract and
never activate a record by itself.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.core.metrics import metrics_registry
from app.memory.service import MemoryRepository

_SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_ -]?key|access[_ -]?token|refresh[_ -]?token|password|secret)\s*[:=]"),
    re.compile(r"\b(sk-[A-Za-z0-9]{16,}|AKIA[A-Z0-9]{12,})\b"),
)


@dataclass(frozen=True)
class CandidateProposal:
    memory_key: str
    content: str
    category: str
    suggested_scope: str
    suggested_visibility: str
    confidence: float
    evidence_refs: tuple[str, ...]
    requires_confirmation: bool = True
    sensitivity: str = "normal"


def _blocked(value: str) -> bool:
    return any(pattern.search(value) for pattern in _SECRET_PATTERNS)


def _format_value(value: str) -> str | None:
    normalized = value.strip().strip("。.!！,，;；:：")
    if not normalized:
        return None
    if re.search(r"(?i)\b(word|docx)\b|word格式|docx格式", normalized):
        return "docx"
    if re.search(r"(?i)\b(pdf)\b|pdf格式", normalized):
        return "pdf"
    if re.search(r"(?i)epsg\s*[:：]?\s*\d+", normalized):
        match = re.search(r"(?i)epsg\s*[:：]?\s*\d+", normalized)
        return match.group(0).upper().replace(" ", "") if match else normalized
    return normalized[:500]


def extract_explicit_candidates(
    message: str,
    *,
    evidence_refs: Iterable[str] = (),
) -> list[CandidateProposal]:
    """Extract only explicit durable preferences and project rules."""

    text = message.strip()
    if not text or _blocked(text):
        return []
    refs = tuple(str(item) for item in evidence_refs if str(item))
    proposals: list[CandidateProposal] = []

    report_match = re.search(
        r"(?:以后|今后|默认|统一).*?(?:报告|报表).*?"
        r"(?:输出|生成|导出|使用)(?:为|成|用)?\s*"
        r"([\w\u4e00-\u9fff ._-]{1,40})",
        text,
        flags=re.IGNORECASE,
    )
    if report_match:
        value = _format_value(report_match.group(1))
        if value in {"docx", "pdf"}:
            proposals.append(
                CandidateProposal(
                    memory_key="report.output_format",
                    content=f"报告默认输出 {value.upper()}",
                    category="preference",
                    suggested_scope="user",
                    suggested_visibility="private",
                    confidence=0.98,
                    evidence_refs=refs,
                )
            )

    language_match = re.search(
        r"(?:以后|今后|默认|请).*?(?:回答|回复|输出).*?(中文|英文|英语|English)", text, re.I
    )
    if language_match:
        value = "中文" if language_match.group(1).lower() in {"中文"} else "English"
        proposals.append(
            CandidateProposal(
                memory_key="assistant.language",
                content=f"回答语言默认使用 {value}",
                category="preference",
                suggested_scope="user",
                suggested_visibility="private",
                confidence=0.95,
                evidence_refs=refs,
            )
        )

    project_match = re.search(
        r"(?:本项目|项目).*?(?:使用|采用|固定为|统一为).*?(EPSG\s*[:：]?\s*\d+|1\s*[:：]\s*\d+)",
        text,
        flags=re.IGNORECASE,
    )
    if project_match:
        value = _format_value(project_match.group(1))
        if value:
            key = (
                "project.coordinate_system"
                if value.upper().startswith("EPSG")
                else "project.base_map_scale"
            )
            label = "坐标系" if key.endswith("coordinate_system") else "底图比例尺"
            proposals.append(
                CandidateProposal(
                    memory_key=key,
                    content=f"项目{label}为 {value}",
                    category="fact",
                    suggested_scope="project",
                    suggested_visibility="project",
                    confidence=0.95,
                    evidence_refs=refs,
                )
            )
    return proposals


class MemoryCandidateExtractor:
    def __init__(self, repository: MemoryRepository, *, enabled: bool = False) -> None:
        self.repository = repository
        self.enabled = enabled

    def extract_and_store(
        self,
        *,
        message: str,
        project_id: str,
        user_id: str,
        conversation_id: str | None = None,
        task_id: str | None = None,
        evidence_refs: Iterable[str] = (),
    ) -> list[dict[str, Any]]:
        proposals = extract_explicit_candidates(message, evidence_refs=evidence_refs)
        if not self.enabled:
            metrics_registry.inc("qcopilot_memory_candidate_shadow_total", value=len(proposals))
            return [
                {
                    "memory_key": proposal.memory_key,
                    "content": proposal.content,
                    "requires_confirmation": proposal.requires_confirmation,
                }
                for proposal in proposals
            ]
        rows: list[dict[str, Any]] = []
        for proposal in proposals:
            if proposal.sensitivity == "secret":
                continue
            rows.append(
                self.repository.create_candidate(
                    project_id=project_id,
                    user_id=user_id,
                    content=proposal.content,
                    memory_key=proposal.memory_key,
                    category=proposal.category,
                    conversation_id=conversation_id,
                    task_id=task_id,
                    evidence_refs=proposal.evidence_refs,
                    suggested_scope=proposal.suggested_scope,
                    suggested_visibility=proposal.suggested_visibility,
                    confidence=proposal.confidence,
                    sensitivity=proposal.sensitivity,
                    extractor_version="rules-v1",
                )
            )
        metrics_registry.inc("qcopilot_memory_candidate_created_total", value=len(rows))
        return rows


__all__ = ["CandidateProposal", "MemoryCandidateExtractor", "extract_explicit_candidates"]
