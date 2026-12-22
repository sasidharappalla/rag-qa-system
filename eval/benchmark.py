"""Measure each retrieval mode on BEIR SciFact: 5,183 abstracts, 300 test claims.

    python -m eval.benchmark

Runs the app's own retrieve() against a temporary index. No API key is needed. The first
run downloads the dataset (3 MB) and the models. Writes eval/scifact_results.json.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import platform
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

URL = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scifact.zip"
CACHE = Path.home() / ".cache" / "docuquery" / "scifact.zip"
OUTPUT = Path(__file__).with_name("scifact_results.json")
K = 10


def load_scifact() -> tuple[dict[str, str], dict[str, str], dict[str, set[str]]]:
    """Return documents, queries and the relevant document IDs for each query."""
    if not CACHE.exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(URL, timeout=60) as response:
            CACHE.write_bytes(response.read())
    with zipfile.ZipFile(CACHE) as archive:

        def lines(name: str) -> io.TextIOWrapper:
            return io.TextIOWrapper(archive.open(f"scifact/{name}"), encoding="utf-8")

        docs = {d["_id"]: f"{d['title']}\n{d['text']}" for d in map(json.loads, lines("corpus.jsonl"))}
        queries = {q["_id"]: q["text"] for q in map(json.loads, lines("queries.jsonl"))}
        relevant: dict[str, set[str]] = {}
        for row in csv.DictReader(lines("qrels/test.tsv"), delimiter="\t"):
            if int(row["score"]) > 0:
                relevant.setdefault(row["query-id"], set()).add(row["corpus-id"])
    return docs, queries, relevant


def score(ranked: list[str], relevant: set[str]) -> tuple[float, float, float]:
    """Return nDCG@K, recall@K and reciprocal rank@K for one query."""
    hits = [i for i, doc_id in enumerate(ranked[:K]) if doc_id in relevant]
    ideal = sum(1 / math.log2(i + 2) for i in range(min(K, len(relevant))))
    ndcg = sum(1 / math.log2(i + 2) for i in hits) / ideal
    return ndcg, len(hits) / len(relevant), 1 / (hits[0] + 1) if hits else 0.0


def main() -> None:
    docs, queries, relevant = load_scifact()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        os.environ["CHROMA_PERSIST_DIR"] = directory
        from app.config import get_settings
        from app.core.retrieval import retrieve
        from app.core.vectorstore import get_vectorstore

        store = get_vectorstore()
        ids = list(docs)
        started = time.perf_counter()
        for i in range(0, len(ids), 1000):
            batch = ids[i : i + 1000]
            store.add_texts([docs[d] for d in batch], [{"chunk_id": d} for d in batch], batch)
        print(f"indexed {len(ids)} documents in {time.perf_counter() - started:.0f}s")

        results = {}
        for mode in ("dense", "hybrid", "rerank"):
            retrieve("warm up", k=K, mode=mode)
            scores, times = [], []
            for query_id, wanted in relevant.items():
                began = time.perf_counter()
                chunks = retrieve(queries[query_id], k=K, mode=mode)
                times.append((time.perf_counter() - began) * 1000)
                scores.append(score([c.chunk_id for c in chunks], wanted))
            times.sort()
            ndcg, recall, mrr = (sum(column) / len(scores) for column in zip(*scores, strict=True))
            results[mode] = {
                f"ndcg@{K}": round(ndcg, 4),
                f"recall@{K}": round(recall, 4),
                f"mrr@{K}": round(mrr, 4),
                "latency_p50_ms": round(times[len(times) // 2], 1),
                "latency_p95_ms": round(times[int(len(times) * 0.95)], 1),
            }
            print(mode, results[mode])

        settings = get_settings()
        report = {
            "dataset": "BEIR SciFact (test)",
            "documents": len(docs),
            "queries": len(relevant),
            "embedding_model": settings.embedding_model,
            "reranker_model": settings.reranker_model,
            "rerank_candidates": settings.rerank_candidates,
            "machine": f"{platform.system()} {platform.machine()}, CPU only",
            "results": results,
        }
        OUTPUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
