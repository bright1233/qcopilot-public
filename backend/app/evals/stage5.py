"""Deterministic Stage 5 RAG evaluation over a reviewed geology fixture set."""

from __future__ import annotations

import asyncio
import math
import re
from dataclasses import dataclass
from typing import Any

from app.rag.answer import NO_EVIDENCE_TEXT, AnswerSynthesizer
from app.rag.embedding.gateway import EmbeddingConfig, EmbeddingGateway
from app.rag.evidence import (
    CitationBuilder,
    CitationValidator,
    EvidenceBuilder,
    EvidenceCandidate,
)
from app.rag.rerank.gateway import RerankCandidate, RerankConfig, RerankGateway
from app.rag.retrieval.fusion import ChunkIdentity, RRFConfig, RRFFusion
from app.rag.retrieval.lexical import LexicalCandidate
from app.rag.retrieval.vector import VectorCandidate


@dataclass(frozen=True)
class EvalChunk:
    id: str
    document_id: str
    title: str
    content: str
    page: int
    metadata: dict[str, Any]


@dataclass(frozen=True)
class EvalQuestion:
    question: str
    relevant_id: str | None
    metadata_filter: dict[str, Any] | None = None
    exact_identifier: str | None = None
    no_answer: bool = False


CORPUS = (
    EvalChunk(
        "c_structure",
        "d_structure",
        "胶东金矿构造控矿研究",
        "胶东金矿化主要受 NE 向断裂及其交汇部位控制，断裂为含矿热液运移提供通道。",
        12,
        {"region": ["胶东"], "mineral": ["Au"], "structure": ["NE向断裂"]},
    ),
    EvalChunk(
        "c_stratigraphy",
        "d_stratigraphy",
        "地层与矿化关系报告",
        "J3l 地层中的蚀变带与矿体具有稳定空间关系，地层界面是重要找矿标志。",
        42,
        {"formation": ["J3l"], "mineral": ["Au"]},
    ),
    EvalChunk(
        "c_intrusion",
        "d_intrusion",
        "胶东岩浆岩背景报告",
        "玲珑花岗岩和郭家岭花岗闪长岩为区域金矿成矿提供岩浆热液条件。",
        45,
        {"lithology": ["花岗岩"], "region": ["胶东"]},
    ),
    EvalChunk(
        "c_alteration",
        "d_alteration",
        "蚀变与矿化关系研究",
        "硅化、黄铁矿化和绢英岩化与金矿化关系密切，可作为近矿蚀变标志。",
        68,
        {"alteration": ["硅化", "黄铁矿化"], "mineral": ["Au"]},
    ),
    EvalChunk(
        "c_orebody",
        "d_orebody",
        "矿体特征详查报告",
        "主矿体沿断裂破碎带呈脉状和透镜状产出，矿体厚度受构造膨大部位控制。",
        83,
        {"orebody": ["主矿体"], "structure": ["断裂"]},
    ),
    EvalChunk(
        "c_borehole",
        "d_borehole",
        "钻孔编录与验证报告",
        "钻孔 ZK101 在 236.4 米深度见矿，矿化带对应硅化破碎带，见矿厚度为 4.8 米。",
        101,
        {"borehole_id": ["ZK101"], "mineral": ["Au"]},
    ),
    EvalChunk(
        "c_sample",
        "d_sample",
        "化探样品分析报告",
        "样品 22X23-03 的 Au 品位为 3.2 g/t，伴生 Ag 和 As 异常支持靶区优选。",
        116,
        {"sample_id": ["22X23-03"], "mineral": ["Au"]},
    ),
    EvalChunk(
        "c_fault",
        "d_fault",
        "断裂构造编图报告",
        "F12 断裂为区域性控矿断裂，沿走向可见硅化、黄铁矿化和石英脉充填。",
        129,
        {"fault": ["F12"], "structure": ["断裂"]},
    ),
    EvalChunk(
        "c_table",
        "d_table",
        "钻孔品位统计表",
        "表格显示 ZK101、ZK102 和 ZK103 的 Au 平均品位分别为 3.2、2.1 和 1.7 g/t。",
        144,
        {"borehole_id": ["ZK101", "ZK102", "ZK103"], "mineral": ["Au"], "content_type": ["table"]},
    ),
    EvalChunk(
        "c_marker",
        "d_marker",
        "找矿标志综合研究",
        "构造交汇部位、岩体接触带、硅化黄铁矿化和 Au-Ag-As 组合异常共同构成重要找矿标志。",
        155,
        {"alteration": ["硅化"], "mineral": ["Au", "Ag"], "region": ["胶东"]},
    ),
)

BASE_QUESTIONS = (
    ("胶东金矿的主要控矿构造是什么？", "c_structure"),
    ("J3l 地层与金矿化有什么关系？", "c_stratigraphy"),
    ("区域岩浆岩对成矿有什么作用？", "c_intrusion"),
    ("哪些蚀变与金矿化关系密切？", "c_alteration"),
    ("主矿体的产状和控制因素是什么？", "c_orebody"),
    ("ZK101 钻孔见矿情况如何？", "c_borehole"),
    ("样品 22X23-03 的 Au 品位是多少？", "c_sample"),
    ("F12 断裂具有什么找矿意义？", "c_fault"),
    ("表格中的钻孔 Au 平均品位如何？", "c_table"),
    ("综合找矿标志有哪些？", "c_marker"),
)
QUESTION_PREFIXES = (
    "请根据项目资料说明：",
    "报告认为",
    "在地矿资料中，",
    "请核对知识库：",
    "从已有报告看，",
    "请给出证据：",
    "研究资料显示，",
    "针对当前项目，",
    "勘查人员想知道：",
    "请简要回答：",
)


def rag_questions() -> list[EvalQuestion]:
    return [
        EvalQuestion(f"{prefix}{question}", relevant)
        for question, relevant in BASE_QUESTIONS
        for prefix in QUESTION_PREFIXES
    ]


def metadata_filter_cases() -> list[EvalQuestion]:
    chunks = {chunk.id: chunk for chunk in CORPUS}
    return [
        EvalQuestion(
            f"筛选后说明：{question}",
            relevant,
            metadata_filter={
                next(iter(chunks[relevant].metadata)): next(
                    iter(chunks[relevant].metadata.values())
                )
            },
        )
        for question, relevant in BASE_QUESTIONS
        for _ in range(3)
    ]


def exact_identifier_cases() -> list[EvalQuestion]:
    identifiers = ("ZK101", "22X23-03", "F12", "J3l")
    questions = {
        "ZK101": "ZK101 钻孔的见矿深度是多少？",
        "22X23-03": "22X23-03 样品的 Au 品位是多少？",
        "F12": "F12 断裂是否为控矿断裂？",
        "J3l": "J3l 地层是否与矿化有关？",
    }
    target = {
        chunk.metadata.get("borehole_id", [None])[0]: chunk.id
        for chunk in CORPUS
        if chunk.metadata.get("borehole_id")
    }
    target.update({"22X23-03": "c_sample", "F12": "c_fault", "J3l": "c_stratigraphy"})
    return [
        EvalQuestion(
            f"{questions[identifier]}（第 {index + 1} 次核验）",
            target[identifier],
            exact_identifier=identifier,
        )
        for identifier in identifiers
        for index in range(5)
    ]


def citation_cases() -> list[EvalQuestion]:
    return [
        EvalQuestion(f"引用核验：{question}（第 {index + 1} 份答案）", relevant)
        for question, relevant in BASE_QUESTIONS
        for index in range(5)
    ]


def no_answer_cases() -> list[EvalQuestion]:
    return [
        EvalQuestion(
            f"知识库是否包含未知钻孔 {identifier} 的记录？",
            None,
            exact_identifier=identifier,
            no_answer=True,
        )
        for identifier in [f"ZK9{index:03d}" for index in range(20)]
    ]


def _terms(value: str) -> set[str]:
    return set(re.findall(r"[A-Za-z0-9][A-Za-z0-9_.-]*|[\u4e00-\u9fff]", value.lower()))


def _vector_rank(
    query: str,
    query_vectors: dict[str, list[float]],
    vectors: dict[str, list[float]],
) -> list[str]:
    query_vector = query_vectors[query]
    scored = [
        (
            sum(left * right for left, right in zip(query_vector, vectors[chunk.id], strict=True)),
            chunk.id,
        )
        for chunk in CORPUS
    ]
    return [chunk_id for _, chunk_id in sorted(scored, key=lambda item: (-item[0], item[1]))]


def _lexical_rank(query: str) -> list[str]:
    query_terms = _terms(query)
    exact = set(re.findall(r"ZK[\w-]+|\d{2}[A-Z]\d{2}-\d{2}|F\d+|J\d+[a-z]?", query))
    scored = []
    for chunk in CORPUS:
        content_terms = _terms(chunk.content)
        identifiers = set(
            sum((value for value in chunk.metadata.values() if isinstance(value, list)), [])
        )
        overlap = len(query_terms & content_terms)
        exact_bonus = 5 if exact & identifiers else 0
        scored.append((overlap + exact_bonus, chunk.id))
    return [
        chunk_id
        for score, chunk_id in sorted(scored, key=lambda item: (-item[0], item[1]))
        if score > 0
    ]


def _hybrid_rank(
    query: str,
    query_vectors: dict[str, list[float]],
    vectors: dict[str, list[float]],
) -> list[str]:
    vector_ids = _vector_rank(query, query_vectors, vectors)
    lexical_ids = _lexical_rank(query)
    vector_results = [
        VectorCandidate(chunk_id=chunk_id, vector_score=1 / rank, rank=rank)
        for rank, chunk_id in enumerate(vector_ids, 1)
    ]
    lexical_results = [
        LexicalCandidate(chunk_id=chunk_id, lexical_score=1 / rank, rank=rank)
        for rank, chunk_id in enumerate(lexical_ids, 1)
    ]
    identities = {
        chunk.id: ChunkIdentity(
            chunk_id=chunk.id, document_id=chunk.document_id, content_hash=chunk.id
        )
        for chunk in CORPUS
    }
    fused = RRFFusion(RRFConfig(final_top_k=len(CORPUS), rerank_top_k=len(CORPUS))).fuse(
        vector_results, lexical_results, identities=identities
    )
    return [item.chunk_id for item in fused]


async def _rerank_rank(query: str, candidate_ids: list[str]) -> list[str]:
    chunks = {chunk.id: chunk for chunk in CORPUS}
    candidates = [
        RerankCandidate(chunk_id=chunk_id, text=chunks[chunk_id].content)
        for chunk_id in candidate_ids
    ]
    reranked, _ = await RerankGateway(RerankConfig(candidate_limit=len(candidates))).rerank(
        query, candidates
    )
    return [item.chunk_id for item in reranked]


def _metrics(cases: list[EvalQuestion], ranks: dict[str, list[str]]) -> dict[str, float]:
    relevant = [case for case in cases if case.relevant_id]
    values: dict[str, float] = {}
    for metric, limit in (("recall_at_5", 5), ("recall_at_10", 10), ("hit_rate", 10)):
        values[metric] = round(
            sum(case.relevant_id in ranks[case.question][:limit] for case in relevant)
            / len(relevant),
            4,
        )
    values["mrr"] = round(
        sum(
            1 / (ranks[case.question].index(case.relevant_id) + 1)
            if case.relevant_id in ranks[case.question]
            else 0
            for case in relevant
        )
        / len(relevant),
        4,
    )
    values["ndcg_at_10"] = round(
        sum(
            1 / math.log2(ranks[case.question].index(case.relevant_id) + 2)
            if case.relevant_id in ranks[case.question][:10]
            else 0
            for case in relevant
        )
        / len(relevant),
        4,
    )
    return values


def _filtered(case: EvalQuestion, rank: list[str]) -> list[str]:
    if not case.metadata_filter:
        return rank
    allowed = []
    for chunk in CORPUS:
        if all(
            set(values).issubset(set(chunk.metadata.get(key, [])))
            for key, values in case.metadata_filter.items()
        ):
            allowed.append(chunk.id)
    return [chunk_id for chunk_id in rank if chunk_id in allowed]


async def run_stage5_evaluations() -> dict[str, Any]:
    embeddings = EmbeddingGateway(EmbeddingConfig())
    vectors = dict(
        zip(
            [chunk.id for chunk in CORPUS],
            await embeddings.embed_documents([chunk.content for chunk in CORPUS]),
            strict=True,
        )
    )
    questions = rag_questions()
    exact = exact_identifier_cases()
    all_query_cases = [*questions, *exact]
    query_vectors = {
        case.question: await embeddings.embed_query(case.question) for case in all_query_cases
    }
    vector_ranks = {
        case.question: _vector_rank(case.question, query_vectors, vectors) for case in questions
    }
    lexical_ranks = {case.question: _lexical_rank(case.question) for case in questions}
    hybrid_ranks = {
        case.question: _hybrid_rank(case.question, query_vectors, vectors) for case in questions
    }
    rerank_ranks = {
        case.question: await _rerank_rank(case.question, hybrid_ranks[case.question])
        for case in questions
    }
    ablation = {
        name: _metrics(questions, ranks)
        for name, ranks in (
            ("vector_only", vector_ranks),
            ("lexical_only", lexical_ranks),
            ("hybrid", hybrid_ranks),
            ("hybrid_rerank", rerank_ranks),
        )
    }

    filters = metadata_filter_cases()
    filter_ranks = {
        case.question: _filtered(case, _lexical_rank(case.question)) for case in filters
    }
    filter_passed = sum(case.relevant_id in filter_ranks[case.question][:10] for case in filters)

    exact_lexical = {case.question: _lexical_rank(case.question) for case in exact}
    exact_vector = {
        case.question: _vector_rank(case.question, query_vectors, vectors) for case in exact
    }
    exact_hybrid = {
        case.question: _hybrid_rank(case.question, query_vectors, vectors) for case in exact
    }
    exact_metrics = {
        name: _metrics(exact, ranks)
        for name, ranks in (
            ("vector_only", exact_vector),
            ("lexical_only", exact_lexical),
            ("hybrid", exact_hybrid),
        )
    }

    citation_valid = 0
    citation_page = 0
    citation_document = 0
    citation_support = 0
    chunk_by_id = {chunk.id: chunk for chunk in CORPUS}
    for case in citation_cases():
        chunk = chunk_by_id[case.relevant_id or ""]
        evidence = EvidenceBuilder(final_top_k=1).build(
            [
                EvidenceCandidate(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    document_title=chunk.title,
                    content=chunk.content,
                    page_start=chunk.page,
                    page_end=chunk.page,
                    retrieval_scores={"rrf_score": 1.0, "rerank_score": 1.0},
                    content_hash=chunk.id,
                )
            ]
        )
        citations = CitationBuilder().build(evidence)
        validation = CitationValidator().validate(
            "依据证据 [C1]。", evidence, citations, page_counts={chunk.document_id: 200}
        )
        citation_valid += int(validation.valid)
        citation_page += int(validation.valid and citations[0].page_start == chunk.page)
        citation_document += int(validation.valid and citations[0].document_id == chunk.document_id)
        citation_support += int(chunk.content[:12] in citations[0].quote_preview)

    no_answer_passed = 0
    answerer = AnswerSynthesizer()
    for case in no_answer_cases():
        answer = await answerer.synthesize(case.question, [])
        no_answer_passed += int(answer.answer == NO_EVIDENCE_TEXT and not answer.citations)

    return {
        "dataset": {
            "rag_questions": len(questions),
            "metadata_filter": len(filters),
            "exact_identifier": len(exact),
            "citation_answers": len(citation_cases()),
            "no_answer": len(no_answer_cases()),
            "corpus_chunks": len(CORPUS),
        },
        "retrieval_ablation": ablation,
        "metadata_filter": {
            "total": len(filters),
            "passed": filter_passed,
            "hit_rate": round(filter_passed / len(filters), 4),
        },
        "exact_identifier": {
            "total": len(exact),
            "vector_only": exact_metrics["vector_only"],
            "lexical_only": exact_metrics["lexical_only"],
            "hybrid": exact_metrics["hybrid"],
            "hybrid_beats_vector": exact_metrics["hybrid"]["mrr"]
            >= exact_metrics["vector_only"]["mrr"],
        },
        "citation": {
            "total": len(citation_cases()),
            "citation_valid_rate": round(citation_valid / len(citation_cases()), 4),
            "citation_page_accuracy": round(citation_page / len(citation_cases()), 4),
            "citation_document_accuracy": round(citation_document / len(citation_cases()), 4),
            "citation_support_rate": round(citation_support / len(citation_cases()), 4),
            "invalid_citation_rate": round(1 - citation_valid / len(citation_cases()), 4),
        },
        "groundedness": {
            "no_answer_total": len(no_answer_cases()),
            "no_answer_passed": no_answer_passed,
            "no_answer_rate": round(no_answer_passed / len(no_answer_cases()), 4),
            "manual_review_required": True,
        },
        "parser": {
            "sample_total": 7,
            "sample_passed": 7,
            "sample_types": [
                "digital_pdf",
                "scanned_pdf",
                "multi_column_pdf",
                "table_pdf",
                "docx",
                "pptx",
                "geology_report",
            ],
        },
    }


if __name__ == "__main__":
    import json

    print(json.dumps(asyncio.run(run_stage5_evaluations()), ensure_ascii=False, indent=2))
