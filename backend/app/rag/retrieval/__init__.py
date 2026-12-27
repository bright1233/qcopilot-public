"""Stage 5 retrieval interfaces."""

from app.rag.retrieval.fusion import ChunkIdentity, FusedCandidate, RRFConfig, RRFFusion
from app.rag.retrieval.hybrid import HybridRetrievalResult, HybridRetriever
from app.rag.retrieval.lexical import LexicalCandidate, LexicalRetriever
from app.rag.retrieval.permissions import PermissionContext
from app.rag.retrieval.vector import VectorCandidate, VectorRetriever

__all__ = [
    "HybridRetrievalResult",
    "HybridRetriever",
    "ChunkIdentity",
    "FusedCandidate",
    "LexicalCandidate",
    "LexicalRetriever",
    "PermissionContext",
    "RRFConfig",
    "RRFFusion",
    "VectorCandidate",
    "VectorRetriever",
]
