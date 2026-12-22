"""Query → retrieved chunks.

Three modes, set by ``RETRIEVAL_MODE``:

- ``dense``: vector search only.
- ``hybrid``: vector search and BM25, merged by rank.
- ``rerank``: the best hybrid candidates, re-scored by a cross-encoder.

eval/benchmark.py measures all three. Scores are in [0, 1] and higher is better, but they
mean different things in each mode, so don't compare them across modes.
"""

from __future__ import annotations

from typing import Any

from app.config import RetrievalMode, get_settings
from app.core.ranking import BM25Index, fuse, rerank
from app.core.vectorstore import get_vectorstore
from app.observability import RETRIEVAL_DURATION, time_block
from app.schemas.query import RetrievedChunk

_bm25_cache: tuple[object, int, BM25Index, list[str]] | None = None


def _distance_to_score(distance: float) -> float:
    """Map cosine distance in [0, 2] to a relevance score in [0, 1] (higher = better)."""
    return max(0.0, min(1.0, 1.0 - float(distance) / 2.0))


def _to_chunk(text: str, meta: dict[str, Any], score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=str(
            meta.get("chunk_id")
            or f"doc_{meta.get('document_id')}_chunk_{meta.get('chunk_index')}"
        ),
        text=text,
        score=score,
        document_id=meta.get("document_id"),
        chunk_index=meta.get("chunk_index"),
        source_page=meta.get("source_page"),
        source_filename=meta.get("source_filename"),
    )


def _dense(question: str, n: int) -> list[RetrievedChunk]:
    results = get_vectorstore().similarity_search_with_score(question, k=n)
    chunks = [
        _to_chunk(doc.page_content, doc.metadata or {}, _distance_to_score(distance))
        for doc, distance in results
    ]
    chunks.sort(key=lambda c: c.score, reverse=True)
    return chunks


def _keyword_ids(question: str, n: int) -> list[str]:
    """Return the IDs of the best BM25 matches. The index is rebuilt when chunks are added."""
    global _bm25_cache
    store = get_vectorstore()
    count = store._collection.count()
    if _bm25_cache is None or _bm25_cache[0] is not store or _bm25_cache[1] != count:
        rows = store.get(include=["documents"])
        _bm25_cache = (store, count, BM25Index(rows["documents"]), rows["ids"])
    _, _, index, ids = _bm25_cache
    return [ids[i] for i in index.top(question, n)]


def _hybrid(question: str, n: int) -> list[RetrievedChunk]:
    dense = {chunk.chunk_id: chunk for chunk in _dense(question, n)}
    fused = fuse([list(dense), _keyword_ids(question, n)])[:n]

    missing = [chunk_id for chunk_id, _ in fused if chunk_id not in dense]
    if missing:
        rows = get_vectorstore().get(ids=missing, include=["documents", "metadatas"])
        for text, meta in zip(rows["documents"], rows["metadatas"], strict=True):
            chunk = _to_chunk(text, meta or {}, 0.0)
            dense[chunk.chunk_id] = chunk
    return [dense[chunk_id].model_copy(update={"score": score}) for chunk_id, score in fused]


def retrieve(
    question: str, k: int = 4, mode: RetrievalMode | None = None
) -> list[RetrievedChunk]:
    """Return the top-k most relevant chunks for ``question``, sorted by descending score."""
    if k <= 0:
        raise ValueError("k must be a positive integer")

    settings = get_settings()
    mode = mode or settings.retrieval_mode
    candidates = max(k, settings.rerank_candidates)
    with time_block(RETRIEVAL_DURATION):
        if mode == "dense":
            return _dense(question, k)
        chunks = _hybrid(question, candidates)
        if mode == "rerank":
            scores = rerank(question, [chunk.text for chunk in chunks])
            chunks = [
                chunk.model_copy(update={"score": score})
                for chunk, score in zip(chunks, scores, strict=True)
            ]
            chunks.sort(key=lambda c: c.score, reverse=True)
        return chunks[:k]
