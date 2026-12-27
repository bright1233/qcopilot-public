"""Versioned knowledge-ingestion pipeline contracts.

The visual editor and the ingestion worker share this registry.  Keeping the
contract here prevents the UI from inventing parameters which the worker would
silently ignore and gives us a small, deterministic validation boundary before
any document is indexed.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

PIPELINE_NODE_TYPES: tuple[dict[str, Any], ...] = (
    {
        "type": "source.upload",
        "label": "上传内容",
        "category": "source",
        "version": "v1",
        "inputs": [],
        "outputs": [{"name": "document", "type": "Document"}],
        "config_schema": {
            "type": "object",
            "properties": {"accepted_types": {"type": "array", "default": ["pdf", "docx", "txt"]}},
        },
    },
    {
        "type": "parse.document",
        "label": "解析 / OCR",
        "category": "parse",
        "version": "v1",
        "inputs": [{"name": "document", "type": "Document", "required": True}],
        "outputs": [{"name": "elements", "type": "Elements"}],
        "config_schema": {
            "type": "object",
            "required": ["parser"],
            "properties": {
                "parser": {
                    "type": "string",
                    "enum": ["auto", "mineru", "pymupdf", "docling"],
                    "default": "auto",
                },
                "ocr": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "type": "clean.text",
        "label": "清洗文本",
        "category": "transform",
        "version": "v1",
        "inputs": [{"name": "elements", "type": "Elements", "required": True}],
        "outputs": [{"name": "clean_elements", "type": "Elements"}],
        "config_schema": {
            "type": "object",
            "properties": {
                "remove_headers": {"type": "boolean", "default": True},
                "normalize_whitespace": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "type": "structure.extract",
        "label": "结构识别",
        "category": "transform",
        "version": "v1",
        "inputs": [{"name": "elements", "type": "Elements", "required": True}],
        "outputs": [{"name": "structured", "type": "StructuredDocument"}],
        "config_schema": {
            "type": "object",
            "properties": {
                "detect_tables": {"type": "boolean", "default": True},
                "detect_headings": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "type": "chunk.text",
        "label": "分块",
        "category": "transform",
        "version": "v1",
        "inputs": [{"name": "document", "type": "StructuredDocument", "required": True}],
        "outputs": [{"name": "chunks", "type": "Chunks"}],
        "config_schema": {
            "type": "object",
            "required": ["strategy", "max_tokens"],
            "properties": {
                "strategy": {
                    "type": "string",
                    "enum": ["general", "parent_child", "qa"],
                    "default": "general",
                },
                "max_tokens": {"type": "integer", "minimum": 64, "maximum": 4096, "default": 512},
                "overlap_tokens": {"type": "integer", "minimum": 0, "maximum": 512, "default": 64},
            },
        },
    },
    {
        "type": "metadata.geology",
        "label": "地矿元数据",
        "category": "metadata",
        "version": "v1",
        "inputs": [{"name": "chunks", "type": "Chunks", "required": True}],
        "outputs": [{"name": "enriched_chunks", "type": "Chunks"}],
        "config_schema": {
            "type": "object",
            "properties": {
                "dictionary_id": {"type": "string", "default": "geology_cn"},
                "fields": {"type": "array", "default": ["矿种", "成矿带", "构造"]},
            },
        },
    },
    {
        "type": "embedding.generate",
        "label": "向量化",
        "category": "index",
        "version": "v1",
        "inputs": [{"name": "chunks", "type": "Chunks", "required": True}],
        "outputs": [{"name": "vectors", "type": "Vectors"}],
        "config_schema": {
            "type": "object",
            "required": ["model"],
            "properties": {
                "model": {"type": "string", "default": "configured"},
                "batch_size": {"type": "integer", "minimum": 1, "maximum": 256, "default": 32},
            },
        },
    },
    {
        "type": "index.build",
        "label": "建立索引",
        "category": "index",
        "version": "v1",
        "inputs": [{"name": "vectors", "type": "Vectors", "required": True}],
        "outputs": [{"name": "index", "type": "KnowledgeIndex"}],
        "config_schema": {
            "type": "object",
            "properties": {
                "vector": {"type": "boolean", "default": True},
                "full_text": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "type": "retrieval.test",
        "label": "检索测试",
        "category": "quality",
        "version": "v1",
        "inputs": [{"name": "index", "type": "KnowledgeIndex", "required": True}],
        "outputs": [{"name": "evaluation", "type": "RetrievalEvaluation"}],
        "config_schema": {
            "type": "object",
            "properties": {
                "queries": {"type": "array", "default": []},
                "top_k": {"type": "integer", "minimum": 1, "maximum": 50, "default": 8},
            },
        },
    },
    {
        "type": "publish.version",
        "label": "发布版本",
        "category": "release",
        "version": "v1",
        "inputs": [{"name": "evaluation", "type": "RetrievalEvaluation", "required": True}],
        "outputs": [{"name": "published", "type": "KnowledgeVersion"}],
        "config_schema": {
            "type": "object",
            "properties": {
                "require_review": {"type": "boolean", "default": True},
                "min_score": {"type": "number", "minimum": 0, "maximum": 1, "default": 0.8},
            },
        },
    },
)

_NODE_BY_TYPE = {item["type"]: item for item in PIPELINE_NODE_TYPES}


def default_pipeline_definition() -> dict[str, Any]:
    nodes = []
    for index, item in enumerate(PIPELINE_NODE_TYPES):
        config = {}
        for key, schema in item["config_schema"].get("properties", {}).items():
            if "default" in schema:
                config[key] = deepcopy(schema["default"])
        nodes.append(
            {
                "id": f"node_{index + 1}",
                "type": item["type"],
                "version": item["version"],
                "config": config,
                "position": {"x": 80 + (index % 5) * 240, "y": 80 + (index // 5) * 180},
            }
        )
    edges = [
        {
            "source": nodes[index]["id"],
            "source_port": item["outputs"][0]["name"],
            "target": nodes[index + 1]["id"],
            "target_port": PIPELINE_NODE_TYPES[index + 1]["inputs"][0]["name"],
        }
        for index, item in enumerate(PIPELINE_NODE_TYPES[:-1])
    ]
    return {"schema_version": 1, "revision": 1, "status": "draft", "nodes": nodes, "edges": edges}


def validate_pipeline_definition(definition: dict[str, Any]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    nodes = definition.get("nodes") or []
    edges = definition.get("edges") or []
    node_ids = [str(node.get("id", "")) for node in nodes]
    if len(node_ids) != len(set(node_ids)):
        issues.append({"code": "duplicate_node_id", "message": "节点 ID 不能重复"})
    by_id = {node_id: node for node_id, node in zip(node_ids, nodes, strict=True)}
    for node in nodes:
        node_type = node.get("type")
        spec = _NODE_BY_TYPE.get(node_type)
        if not spec:
            issues.append(
                {
                    "code": "unknown_node_type",
                    "node_id": node.get("id"),
                    "message": f"未注册节点类型：{node_type}",
                }
            )
            continue
        config = node.get("config") or {}
        for required in spec["config_schema"].get("required", []):
            if config.get(required) in (None, "", []):
                issues.append(
                    {
                        "code": "missing_parameter",
                        "node_id": node.get("id"),
                        "parameter": required,
                        "message": f"缺少必填参数：{required}",
                    }
                )
    adjacency: dict[str, list[str]] = {node_id: [] for node_id in by_id}
    connected_inputs: set[tuple[str, str]] = set()
    for edge in edges:
        source, target = str(edge.get("source", "")), str(edge.get("target", ""))
        if source not in by_id or target not in by_id:
            issues.append({"code": "dangling_edge", "message": "连线引用了不存在的节点"})
            continue
        source_spec = _NODE_BY_TYPE.get(by_id[source].get("type"))
        target_spec = _NODE_BY_TYPE.get(by_id[target].get("type"))
        source_port = next(
            (
                port
                for port in (source_spec or {}).get("outputs", [])
                if port["name"] == edge.get("source_port")
            ),
            None,
        )
        target_port = next(
            (
                port
                for port in (target_spec or {}).get("inputs", [])
                if port["name"] == edge.get("target_port")
            ),
            None,
        )
        if source_port is None or target_port is None:
            issues.append(
                {
                    "code": "unknown_port",
                    "source": source,
                    "target": target,
                    "message": "连线端口未在节点注册表中定义",
                }
            )
        elif source_port["type"] != target_port["type"]:
            issues.append(
                {
                    "code": "incompatible_port",
                    "source": source,
                    "target": target,
                    "source_type": source_port["type"],
                    "target_type": target_port["type"],
                    "message": f"端口类型不兼容：{source_port['type']} → {target_port['type']}",
                }
            )
        else:
            connected_inputs.add((target, target_port["name"]))
        adjacency[source].append(target)
    for node_id, node in by_id.items():
        spec = _NODE_BY_TYPE.get(node.get("type"))
        for port in (spec or {}).get("inputs", []):
            if port.get("required") and (node_id, port["name"]) not in connected_inputs:
                issues.append(
                    {
                        "code": "missing_input",
                        "node_id": node_id,
                        "port": port["name"],
                        "message": f"缺少必需输入端口：{port['name']}",
                    }
                )
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in visiting:
            issues.append(
                {"code": "cycle", "node_id": node_id, "message": "Pipeline 不允许循环连线"}
            )
            return
        if node_id in visited:
            return
        visiting.add(node_id)
        for target in adjacency[node_id]:
            visit(target)
        visiting.remove(node_id)
        visited.add(node_id)

    for node_id in adjacency:
        visit(node_id)
    return issues


def node_registry() -> list[dict[str, Any]]:
    return deepcopy(list(PIPELINE_NODE_TYPES))
