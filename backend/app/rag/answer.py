from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

from pydantic import BaseModel, Field

from app.llm.gateway import LLMGateway
from app.llm.models import LLMMessage, LLMRequest
from app.prompts.registry import prompt_registry
from app.rag.evidence import (
    Citation,
    CitationBuilder,
    CitationValidationResult,
    CitationValidator,
    Evidence,
)

NO_EVIDENCE_TEXT = "当前知识库中没有找到足够证据支持该问题。"


class GroundedAnswer(BaseModel):
    query: str
    answer: str
    evidences: list[Evidence] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    validation: CitationValidationResult
    no_evidence: bool = False
    warnings: list[str] = Field(default_factory=list)
    retrieval_quality: float | None = None
    evidence_coverage: float | None = None
    citation_count: int = 0


AnswerGenerator = Callable[[str, Sequence[Evidence], Sequence[Citation]], Awaitable[str]]


class AnswerSynthesizer:
    def __init__(
        self,
        *,
        llm_gateway: LLMGateway | None = None,
        generator: AnswerGenerator | None = None,
        min_evidence: int = 1,
    ) -> None:
        self.llm_gateway = llm_gateway
        self.generator = generator
        self.min_evidence = min_evidence
        self.citation_builder = CitationBuilder()
        self.citation_validator = CitationValidator()

    async def synthesize(
        self,
        query: str,
        evidences: Sequence[Evidence],
        *,
        page_counts: dict[str, int] | None = None,
    ) -> GroundedAnswer:
        citations = self.citation_builder.build(evidences)
        if len(evidences) < self.min_evidence:
            validation = self.citation_validator.validate(
                NO_EVIDENCE_TEXT,
                evidences,
                citations,
                require_citations=False,
            )
            return GroundedAnswer(
                query=query,
                answer=NO_EVIDENCE_TEXT,
                evidences=list(evidences),
                citations=citations,
                validation=validation,
                no_evidence=True,
                warnings=["no_evidence"],
                citation_count=0,
            )

        answer = await self._generate(query, evidences, citations)
        if len(answer.strip()) > 1800:
            # A provider fallback must never expose the complete retrieved
            # chunks as the answer body. Keep the answer concise and leave
            # source navigation to the citation metadata.
            answer = self._deterministic_answer(evidences, citations)
        validation = self.citation_validator.validate(
            answer,
            evidences,
            citations,
            page_counts=page_counts,
        )
        warnings: list[str] = []
        if not validation.valid:
            warnings.append("citation_repaired")
            answer = self._deterministic_answer(evidences, citations)
            validation = self.citation_validator.validate(
                answer,
                evidences,
                citations,
                page_counts=page_counts,
            )
        return GroundedAnswer(
            query=query,
            answer=answer,
            evidences=list(evidences),
            citations=citations,
            validation=validation,
            no_evidence=False,
            warnings=warnings,
            retrieval_quality=self._quality(evidences),
            evidence_coverage=min(1.0, len(evidences) / max(self.min_evidence, 1)),
            citation_count=len(citations),
        )

    async def _generate(
        self,
        query: str,
        evidences: Sequence[Evidence],
        citations: Sequence[Citation],
    ) -> str:
        if self.generator is not None:
            return await self.generator(query, evidences, citations)
        if self.llm_gateway is not None:
            # Import lazily to avoid the app.tools -> rag -> answer import
            # cycle during startup; the harness remains the only call path.
            from app.agent.harness import StructuredLLMHarness, canonical_digest

            system_prompt = prompt_registry.get("rag_answer")
            evidence_text = "\n".join(
                f"[{citation.citation_id}] {evidence.document_title} P{evidence.page_start}: "
                f"{evidence.content}"
                for citation, evidence in zip(citations, evidences, strict=False)
            )
            model_harness = StructuredLLMHarness(
                gateway=self.llm_gateway,
                agent_id="rag_answer_synthesizer",
                operation_id=canonical_digest(
                    {
                        "query": query,
                        "evidence_ids": [item.evidence_id for item in evidences],
                        "citation_ids": [item.citation_id for item in citations],
                    }
                ),
                project_id="rag",
                llm_role="synthesizer",
                max_llm_calls=1,
                max_duration_seconds=60,
                max_input_tokens=16_000,
                max_output_tokens=4_000,
            )
            response = await model_harness.chat(
                LLMRequest(
                    role="synthesizer",
                    messages=[
                        LLMMessage(role="system", content=system_prompt),
                        LLMMessage(role="user", content=f"问题：{query}\n证据：\n{evidence_text}"),
                    ],
                    metadata={"prompt_version": "rag_answer@v1"},
                )
            )
            return response.content or ""
        return self._deterministic_answer(evidences, citations)

    @staticmethod
    def _deterministic_answer(evidences: Sequence[Evidence], citations: Sequence[Citation]) -> str:
        if not citations:
            return "当前知识库中没有找到足够证据支持该问题。"
        refs = "、".join(f"[{citation.citation_id}]" for citation in citations)
        return f"已从项目知识库检索到 {len(citations)} 条相关依据，请查看下方来源信息。{refs}"

    @staticmethod
    def _quality(evidences: Sequence[Evidence]) -> float:
        if not evidences:
            return 0.0
        values = [
            evidence.retrieval_scores.get(
                "rerank_score", evidence.retrieval_scores.get("rrf_score", 0.0)
            )
            for evidence in evidences
        ]
        return float(sum(values) / len(values))
