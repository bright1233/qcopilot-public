"""Deterministic mapping from physical template sections to report semantics."""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from pydantic import Field

from app.reporting.domain import (
    DomainModel,
    ReportTemplateDefinition,
    ReportTypeDefinition,
    TemplateSection,
)

SectionMappingStatus = Literal["mapped", "ambiguous", "unmapped"]
TemplateMappingStatus = Literal["resolved", "waiting_user"]


class TemplateSectionBinding(DomainModel):
    """One source heading and its controlled semantic binding."""

    source_section_key: str
    source_title: str
    normalized_title: str
    semantic_section_key: str | None = None
    status: SectionMappingStatus = "unmapped"
    candidates: list[str] = Field(default_factory=list)
    reason: str = ""


class TemplateSemanticMapping(DomainModel):
    """The complete, auditable mapping for one template version."""

    template_id: str
    template_version: int
    report_type: str
    status: TemplateMappingStatus
    bindings: list[TemplateSectionBinding]
    missing_required_sections: list[str] = Field(default_factory=list)
    missing_optional_sections: list[str] = Field(default_factory=list)
    ambiguous_template_sections: list[str] = Field(default_factory=list)
    unmapped_template_sections: list[str] = Field(default_factory=list)
    reason: str = ""

    def semantic_key_for(self, source_section_key: str) -> str | None:
        """Return a key only for an unambiguous mapping."""

        for binding in self.bindings:
            if binding.source_section_key == source_section_key and binding.status == "mapped":
                return binding.semantic_section_key
        return None

    def source_key_for(self, semantic_section_key: str) -> str | None:
        """Return a physical key only when the semantic key has one owner."""

        matches = [
            binding.source_section_key
            for binding in self.bindings
            if binding.status == "mapped"
            and binding.semantic_section_key == semantic_section_key
        ]
        return matches[0] if len(matches) == 1 else None


_LEADING_NUMBER = re.compile(
    r"^\s*(?:第\s*)?\d+(?:\.\d+)*\s*(?:章|节)?\s*[、.．:：\-—]*"
)
_SEPARATOR = re.compile(r"[\s\t\r\n、，。,\.．:：；;·()（）【】\[\]{}]+")

_COMMON_ALIASES: dict[str, tuple[str, ...]] = {
    "overview": ("项目概况", "项目基本情况", "项目简介", "概况"),
    "conclusion": ("结论与建议", "结论建议", "结论", "处置建议"),
    "assessment": ("综合评价", "风险分析", "风险评估", "评价分析"),
    "survey": ("普查范围与方法", "调查范围与方法", "普查范围", "调查范围"),
    "hazards": ("隐患因素清单", "隐患清单", "致灾因素清单", "隐患排查结果"),
    "geology": ("地质背景", "地质概况", "地质条件"),
    "monitoring": ("监测现状", "监测情况", "监测数据"),
    "data_summary": ("数据基础", "数据概况", "数据汇总", "数据摘要"),
    "trend": ("趋势分析", "变化趋势", "监测趋势"),
    "warning": ("预警分析", "预警", "风险预警"),
    "orebody": ("矿体特征", "矿体"),
    "resources": ("资源量", "资源储量", "储量估算"),
    "work": ("工作方法", "勘查工作", "工作部署"),
    "exploration_results": ("勘查成果", "勘查结果", "成果分析"),
    "analysis": ("综合分析", "技术分析", "分析结果", "综合研判"),
}

_REPORT_TYPE_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "hidden_hazard_survey": {
        "survey": ("普查范围与方法", "普查范围及方法"),
        "hazards": ("隐患因素清单", "隐蔽致灾因素清单", "隐患清单"),
        "assessment": ("风险分析", "风险评价", "风险评估"),
    },
    "project_summary": {
        "data_summary": ("数据基础", "数据来源与基础"),
        "analysis": ("综合分析", "技术分析", "综合分析与评价"),
    },
}


class TemplateSemanticMapper:
    """Map template headings without allowing fuzzy or implicit winner selection."""

    def map(
        self,
        template: ReportTemplateDefinition,
        report_type: ReportTypeDefinition,
    ) -> TemplateSemanticMapping:
        allowed = list(
            dict.fromkeys([*report_type.required_sections, *report_type.optional_sections])
        )
        aliases = self._aliases_for(report_type.type_id, allowed)
        bindings: list[TemplateSectionBinding] = []

        for section in template.section_schema:
            candidates = self._candidates(section, allowed, aliases)
            if len(candidates) == 1:
                bindings.append(
                    TemplateSectionBinding(
                        source_section_key=section.section_key,
                        source_title=section.title,
                        normalized_title=self.normalize_title(section.title),
                        semantic_section_key=candidates[0],
                        status="mapped",
                        candidates=candidates,
                        reason="exact semantic key or registered title alias",
                    )
                )
            elif candidates:
                bindings.append(
                    TemplateSectionBinding(
                        source_section_key=section.section_key,
                        source_title=section.title,
                        normalized_title=self.normalize_title(section.title),
                        status="ambiguous",
                        candidates=candidates,
                        reason="more than one semantic section matches this heading",
                    )
                )
            else:
                bindings.append(
                    TemplateSectionBinding(
                        source_section_key=section.section_key,
                        source_title=section.title,
                        normalized_title=self.normalize_title(section.title),
                        reason="no registered semantic section matches this heading",
                    )
                )

        bindings = self._mark_duplicate_semantics(bindings)
        mapped = {
            binding.semantic_section_key
            for binding in bindings
            if binding.status == "mapped" and binding.semantic_section_key
        }
        missing_required = [key for key in report_type.required_sections if key not in mapped]
        missing_optional = [key for key in report_type.optional_sections if key not in mapped]
        ambiguous = [
            binding.source_section_key
            for binding in bindings
            if binding.status == "ambiguous"
        ]
        unmapped = [
            binding.source_section_key
            for binding in bindings
            if binding.status == "unmapped"
        ]
        problems = [
            bool(missing_required),
            bool(ambiguous),
            bool(unmapped),
        ]
        status: TemplateMappingStatus = "waiting_user" if any(problems) else "resolved"
        reason = "semantic section mapping is complete"
        if status == "waiting_user":
            reason = "template section mapping requires explicit user review"
        return TemplateSemanticMapping(
            template_id=template.template_id,
            template_version=template.version,
            report_type=report_type.type_id,
            status=status,
            bindings=bindings,
            missing_required_sections=missing_required,
            missing_optional_sections=missing_optional,
            ambiguous_template_sections=ambiguous,
            unmapped_template_sections=unmapped,
            reason=reason,
        )

    @staticmethod
    def normalize_title(title: str) -> str:
        text = unicodedata.normalize("NFKC", title or "")
        text = _LEADING_NUMBER.sub("", text)
        return _SEPARATOR.sub("", text).lower()

    def _aliases_for(self, report_type: str, allowed: list[str]) -> dict[str, set[str]]:
        result: dict[str, set[str]] = {key: {self.normalize_title(key)} for key in allowed}
        for key in allowed:
            result[key].update(self.normalize_title(item) for item in _COMMON_ALIASES.get(key, ()))
            result[key].update(
                self.normalize_title(item)
                for item in _REPORT_TYPE_ALIASES.get(report_type, {}).get(key, ())
            )
        return result

    def _candidates(
        self,
        section: TemplateSection,
        allowed: list[str],
        aliases: dict[str, set[str]],
    ) -> list[str]:
        section_key = section.section_key
        normalized_title = self.normalize_title(section.title)
        direct = [key for key in allowed if section_key == key]
        if direct:
            return direct
        return [key for key in allowed if normalized_title in aliases.get(key, set())]

    @staticmethod
    def _mark_duplicate_semantics(
        bindings: list[TemplateSectionBinding],
    ) -> list[TemplateSectionBinding]:
        owners: dict[str, list[str]] = {}
        for binding in bindings:
            if binding.status == "mapped" and binding.semantic_section_key:
                owners.setdefault(binding.semantic_section_key, []).append(
                    binding.source_section_key
                )
        duplicate_keys = {key for key, values in owners.items() if len(values) > 1}
        if not duplicate_keys:
            return bindings
        updated: list[TemplateSectionBinding] = []
        for binding in bindings:
            if binding.semantic_section_key in duplicate_keys:
                updated.append(
                    binding.model_copy(
                        update={
                            "semantic_section_key": None,
                            "status": "ambiguous",
                            "candidates": [binding.semantic_section_key],
                            "reason": "multiple template headings map to the same semantic section",
                        }
                    )
                )
            else:
                updated.append(binding)
        return updated
