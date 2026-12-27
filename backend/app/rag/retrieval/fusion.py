from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, Field

from app.rag.retrieval.lexical import LexicalCandidate
from app.rag.retrieval.vector import VectorCandidate


class RRFConfig(BaseModel):
    vector_top_k: int = Field(default=30, ge=1)
    lexical_top_k: int = Field(default=30, ge=1)
    fusion_top_k: int = Field(default=30, ge=1)
    rerank_top_k: int = Field(default=20, ge=1)
    final_top_k: int = Field(default=8, ge=1)
    rrf_k: int = Field(default=60, ge=1)
    max_chunks_per_document: int = Field(default=4, ge=1)
    max_chunks_per_section: int = Field(default=2, ge=1)


class ChunkIdentity(BaseModel):
    chunk_id: str
    document_id: str
    section_key: str = ""
    content_hash: str = ""
    parent_chunk_id: str | None = None


class FusedCandidate(BaseModel):
    chunk_id: str
    rrf_score: float
    rank: int = Field(ge=1)
    vector_rank: int | None = None
    lexical_rank: int | None = None
    document_id: str | None = None
    section_key: str | None = None


class RRFFusion:
    def __init__(self, config: RRFConfig | None = None) -> None:
        self.config = config or RRFConfig()

    def fuse(
        self,
        vector_results: Sequence[VectorCandidate],
        lexical_results: Sequence[LexicalCandidate],
        *,
        identities: dict[str, ChunkIdentity] | None = None,
        explicit_single_document: bool = False,
    ) -> list[FusedCandidate]:
        identities = identities or {}
        scores: dict[str, float] = {}
        vector_ranks: dict[str, int] = {}
        lexical_ranks: dict[str, int] = {}
        for result in vector_results[: self.config.vector_top_k]:
            scores[result.chunk_id] = scores.get(result.chunk_id, 0) + self._rrf(result.rank)
            vector_ranks[result.chunk_id] = result.rank
        for result in lexical_results[: self.config.lexical_top_k]:
            scores[result.chunk_id] = scores.get(result.chunk_id, 0) + self._rrf(result.rank)
            lexical_ranks[result.chunk_id] = result.rank

        ordered = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))
        selected: list[FusedCandidate] = []
        seen_hashes: set[str] = set()
        seen_parent_ids: set[str] = set()
        document_counts: dict[str, int] = {}
        section_counts: dict[tuple[str, str], int] = {}
        for chunk_id in ordered:
            identity = identities.get(chunk_id)
            if identity and self._is_duplicate(identity, seen_hashes, seen_parent_ids):
                continue
            document_id = identity.document_id if identity else None
            section_key = identity.section_key if identity else None
            if not explicit_single_document and identity:
                if document_counts.get(document_id, 0) >= self.config.max_chunks_per_document:
                    continue
                section = (document_id, identity.section_key)
                if section_counts.get(section, 0) >= self.config.max_chunks_per_section:
                    continue
            selected.append(
                FusedCandidate(
                    chunk_id=chunk_id,
                    rrf_score=scores[chunk_id],
                    rank=len(selected) + 1,
                    vector_rank=vector_ranks.get(chunk_id),
                    lexical_rank=lexical_ranks.get(chunk_id),
                    document_id=document_id,
                    section_key=section_key,
                )
            )
            if identity:
                if identity.content_hash:
                    seen_hashes.add(identity.content_hash)
                seen_parent_ids.add(identity.parent_chunk_id or identity.chunk_id)
                document_counts[document_id] = document_counts.get(document_id, 0) + 1
                section = (document_id, identity.section_key)
                section_counts[section] = section_counts.get(section, 0) + 1
            if len(selected) >= self.config.fusion_top_k:
                break
        return selected

    def _rrf(self, rank: int) -> float:
        return 1.0 / (self.config.rrf_k + rank)

    @staticmethod
    def _is_duplicate(
        identity: ChunkIdentity,
        seen_hashes: set[str],
        seen_parent_ids: set[str],
    ) -> bool:
        if identity.content_hash and identity.content_hash in seen_hashes:
            return True
        parent_key = identity.parent_chunk_id or identity.chunk_id
        return parent_key in seen_parent_ids
