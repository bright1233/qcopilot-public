from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.repositories.factory import governance_repository

QueryStrategy = Literal["agent", "attr", "file"]


class QueryStrategyDecision(BaseModel):
    strategy: QueryStrategy
    confidence: float = Field(ge=0, le=1)
    reason_codes: list[str] = Field(default_factory=list)
    needs_user_clarification: bool = False
    question: str | None = None


class QueryStrategyResolver:
    """Choose the least expensive safe query path before planning SQL."""

    VERSION = "query-strategy-v1"

    _FILE_WORDS = ("文件", "附件", "上传", "文档", "file", "csv", "geojson", "shp")
    _AGENT_WORDS = (
        "空间", "哪里", "区域", "图层", "栅格", "地图", "范围", "相交", "缓冲",
        "附近", "叠加", "成矿概率", "空间关系", "市", "县", "区", "行政区",
    )

    @classmethod
    def resolve(cls, message: str, requested: QueryStrategy | None = None) -> QueryStrategyDecision:
        text = message.strip().lower()
        if requested is not None:
            return QueryStrategyDecision(
                strategy=requested, confidence=1.0, reason_codes=["explicit_strategy"]
            )
        if any(word in text for word in cls._FILE_WORDS):
            return QueryStrategyDecision(
                strategy="file", confidence=0.94, reason_codes=["file_signal"]
            )
        if any(word in text for word in cls._AGENT_WORDS):
            return QueryStrategyDecision(
                strategy="agent", confidence=0.91, reason_codes=["spatial_or_complex_signal"]
            )
        if not text:
            return QueryStrategyDecision(
                strategy="attr", confidence=0.0, needs_user_clarification=True,
                reason_codes=["empty_query"], question="请描述需要查询的属性或统计内容。",
            )
        return QueryStrategyDecision(
            strategy="attr", confidence=0.82, reason_codes=["attribute_default"]
        )


class AttrStrategy:
    """Deterministic attribute/aggregate strategy boundary.

    The underlying team still owns schema resolution and SQLGlot validation,
    but this boundary rejects spatial plans when a caller explicitly selected
    the attribute mode. That keeps the three product modes semantically
    distinct instead of using the strategy as a display label only.
    """

    def prepare(self, team: Any, request: Any) -> dict[str, Any]:
        prepared = team.prepare(request)
        intent = prepared.get("intent") or {}
        if (
            getattr(request, "strategy", None) is not None
            and (
                intent.get("query_type") in {"spatial", "hybrid"}
                or intent.get("output_type") == "layer"
            )
        ):
            return {
                "status": "waiting_user",
                "strategy": "attr",
                "strategy_decision": {
                    "strategy": "attr",
                    "confidence": 1.0,
                    "reason_codes": ["explicit_strategy_conflict"],
                    "needs_user_clarification": True,
                    "question": "该问题包含空间分析，请改用 Agent 策略。",
                },
                "question": "该问题包含空间分析，请改用 Agent 策略。",
                "requires_confirmation": False,
            }
        prepared["strategy"] = "attr"
        return prepared


class AgentStrategy:
    """Agent-team boundary for spatial, raster and complex query plans."""

    def prepare(self, team: Any, request: Any) -> dict[str, Any]:
        prepared = team.prepare(request)
        intent = prepared.get("intent") or {}
        if intent.get("query_type") == "metadata":
            return {
                "status": "waiting_user",
                "strategy": "agent",
                "strategy_decision": {
                    "strategy": "agent",
                    "confidence": 1.0,
                    "reason_codes": ["explicit_strategy_conflict"],
                    "needs_user_clarification": True,
                    "question": "该问题只是元数据查询，请改用 Attr 或 File 策略。",
                },
                "question": "该问题只是元数据查询，请改用 Attr 或 File 策略。",
                "requires_confirmation": False,
            }
        prepared["strategy"] = "agent"
        return prepared


class FileStrategy:
    """Read registered project-file metadata through the governance boundary."""

    _FILE_WORDS = QueryStrategyResolver._FILE_WORDS

    def prepare(self, *, message: str, project_id: str | None, metadata: dict) -> dict:
        if not project_id:
            return {
                "status": "waiting_user",
                "strategy": "file",
                "question": "文件查询缺少项目范围。",
                "requires_confirmation": False,
            }
        requested_file_id = str(metadata.get("file_id") or "").strip() or None
        keyword = str(metadata.get("file_keyword") or "").strip() or None
        resource_type = str(metadata.get("resource_type") or "").strip().lower()
        if not resource_type and (
            requested_file_id
            or keyword
            or any(word in message.strip().lower() for word in self._FILE_WORDS)
        ):
            resource_type = "file"
        if resource_type not in {"file", "文件"}:
            return {
                "status": "waiting_user",
                "strategy": "file",
                "question": "File 策略只允许查询项目文件资产。",
                "error_code": "FILE_RESOURCE_TYPE_INVALID",
                "requires_confirmation": False,
            }
        try:
            limit = max(1, min(int(metadata.get("limit", 50)), 100))
            offset = max(0, int(metadata.get("offset", 0)))
        except (TypeError, ValueError):
            return {
                "status": "waiting_user",
                "strategy": "file",
                "question": "文件分页参数无效。",
                "error_code": "FILE_PAGINATION_INVALID",
                "requires_confirmation": False,
            }
        if requested_file_id:
            record = governance_repository.get_data(requested_file_id)
            if not record or str(record.get("project_id")) != str(project_id) or str(
                record.get("asset_type") or record.get("type")
            ).lower() not in {"file", "文件"}:
                return {
                    "status": "waiting_user",
                    "strategy": "file",
                    "question": "文件不存在，或不属于当前项目。",
                    "error_code": "FILE_NOT_FOUND_OR_FORBIDDEN",
                    "requires_confirmation": False,
                }
            records = [record]
        else:
            records = governance_repository.list_data(
                keyword=keyword,
                asset_type="file",
                source=None,
                project_id=project_id,
                status=None,
            )
        total = len(records)
        records = records[offset : offset + limit]
        public_records = [
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "filename": item.get("filename"),
                "content_type": item.get("content_type"),
                "size_bytes": item.get("size_bytes", 0),
                "status": item.get("status"),
                "updated_at": item.get("updated_at"),
                "preview_available": item.get("preview_available", False),
                "source": item.get("source"),
            }
            for item in records
        ]
        return {
            "status": "completed",
            "strategy": "file",
            "strategy_decision": {
                "strategy": "file",
                "confidence": 1.0,
                "reason_codes": ["governance_file_catalog"],
                "needs_user_clarification": False,
            },
            "query_message": message,
            "records": public_records,
            "total_returned": len(public_records),
            "total": total,
            "offset": offset,
            "limit": limit,
            "project_id": project_id,
            "access": "project_scoped_metadata",
            "audit": {
                "action": "data_query.file_catalog",
                "project_id": project_id,
                "file_id": requested_file_id,
                "keyword": keyword,
                "offset": offset,
                "limit": limit,
            },
        }


__all__ = [
    "AgentStrategy",
    "AttrStrategy",
    "FileStrategy",
    "QueryStrategy",
    "QueryStrategyDecision",
    "QueryStrategyResolver",
]
