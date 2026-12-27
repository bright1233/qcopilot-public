from app.rag.retrieval.fusion import ChunkIdentity, RRFConfig, RRFFusion
from app.rag.retrieval.lexical import LexicalCandidate
from app.rag.retrieval.vector import VectorCandidate


def test_rrf_fuses_ranks_without_comparing_score_scales() -> None:
    fused = RRFFusion(RRFConfig(rrf_k=10, fusion_top_k=5)).fuse(
        [
            VectorCandidate(chunk_id="a", vector_score=0.99, rank=1),
            VectorCandidate(chunk_id="b", vector_score=0.98, rank=2),
        ],
        [
            LexicalCandidate(chunk_id="b", lexical_score=100, rank=1),
            LexicalCandidate(chunk_id="a", lexical_score=1, rank=2),
        ],
    )
    assert fused[0].chunk_id in {"a", "b"}
    assert fused[0].rrf_score == fused[1].rrf_score
    assert fused[0].vector_rank is not None
    assert fused[0].lexical_rank is not None


def test_rrf_deduplicates_parent_child_and_limits_document_diversity() -> None:
    vector = [
        VectorCandidate(chunk_id="c1", vector_score=0.9, rank=1),
        VectorCandidate(chunk_id="c2", vector_score=0.8, rank=2),
        VectorCandidate(chunk_id="c3", vector_score=0.7, rank=3),
    ]
    identities = {
        "c1": ChunkIdentity(
            chunk_id="c1", document_id="doc-1", section_key="4.1", content_hash="same"
        ),
        "c2": ChunkIdentity(
            chunk_id="c2", document_id="doc-1", section_key="4.1", content_hash="same"
        ),
        "c3": ChunkIdentity(
            chunk_id="c3",
            document_id="doc-2",
            section_key="1",
            content_hash="other",
        ),
    }
    fused = RRFFusion(
        RRFConfig(fusion_top_k=5, max_chunks_per_document=1, max_chunks_per_section=1)
    ).fuse(vector, [], identities=identities)
    assert [item.chunk_id for item in fused] == ["c1", "c3"]
