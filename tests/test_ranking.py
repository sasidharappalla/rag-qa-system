"""Keyword ranking, rank fusion, and the retrieval modes that use them."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from app.core import retrieval
from app.core.ranking import BM25Index, fuse
from app.core.retrieval import retrieve
from app.core.vectorstore import get_vectorstore


def add(**texts: str) -> None:
    get_vectorstore().add_texts(
        list(texts.values()), [{"chunk_id": i} for i in texts], list(texts)
    )


def test_bm25_prefers_rare_words_and_shorter_texts():
    index = BM25Index(["the error code", "the the the", "the error E4501 code", "error " + "x " * 50])
    assert index.top("what is E4501", 5) == [2]
    assert index.top("error", 5)[-1] == 3
    assert index.top("missing", 5) == []


def test_bm25_accepts_an_empty_collection():
    assert BM25Index([]).top("anything", 5) == []


def test_fuse_rewards_agreement():
    fused = fuse([["a", "b", "c"], ["b", "a", "d"]])
    assert {item for item, _ in fused[:2]} == {"a", "b"}
    assert fuse([["x", "y"], ["x", "z"]])[0] == ("x", pytest.approx(1.0))


def test_hybrid_finds_an_exact_code_and_notices_new_chunks(tmp_stores):
    filler = {f"f{i}": f"General advice number {i} about fixing printers and errors" for i in range(30)}
    add(**filler)
    assert retrieve("error E4501", k=3, mode="hybrid")

    add(target="E4501: replace the fuser unit")
    results = retrieve("error E4501", k=3, mode="hybrid")
    assert "target" in [chunk.chunk_id for chunk in results]
    scores = [chunk.score for chunk in results]
    assert scores == sorted(scores, reverse=True)


def test_rerank_orders_hybrid_candidates_by_the_new_score(tmp_stores, monkeypatch):
    add(a="alpha text", b="beta text", c="gamma text")
    monkeypatch.setattr(
        retrieval, "rerank", lambda query, texts: [0.9 if "gamma" in t else 0.1 for t in texts]
    )
    results = retrieve("text", k=2, mode="rerank")
    assert (results[0].chunk_id, results[0].score) == ("c", 0.9)
    assert len(results) == 2


def test_first_use_from_several_threads_opens_one_store(tmp_stores):
    with ThreadPoolExecutor(8) as pool:
        stores = list(pool.map(lambda _: get_vectorstore(), range(8)))
    assert all(store is stores[0] for store in stores)
