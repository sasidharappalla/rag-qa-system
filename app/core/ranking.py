"""Keyword ranking, rank fusion and reranking, used by retrieval.py."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Hashable, Sequence
from functools import lru_cache
from typing import TypeVar

from app.config import get_settings

T = TypeVar("T", bound=Hashable)

_WORD = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return _WORD.findall(text.lower())


class BM25Index:
    """Okapi BM25 over a fixed list of texts.

    Vector search can miss exact names, codes and numbers. BM25 finds those, but misses
    paraphrases, so the two are used together.
    """

    def __init__(self, texts: Sequence[str], k1: float = 1.2, b: float = 0.75) -> None:
        self._postings: dict[str, list[tuple[int, float]]] = defaultdict(list)
        documents = [Counter(tokenize(text)) for text in texts]
        lengths = [doc.total() for doc in documents]
        average = (sum(lengths) / len(lengths) if lengths else 0.0) or 1.0
        for index, (doc, length) in enumerate(zip(documents, lengths, strict=True)):
            for term, count in doc.items():
                weight = count * (k1 + 1) / (count + k1 * (1 - b + b * length / average))
                self._postings[term].append((index, weight))
        self._idf = {
            term: math.log(1 + (len(texts) - len(hits) + 0.5) / (len(hits) + 0.5))
            for term, hits in self._postings.items()
        }

    def top(self, query: str, n: int) -> list[int]:
        """Return up to n text indexes, best first. Texts sharing no word are left out."""
        scores: dict[int, float] = defaultdict(float)
        for term in tokenize(query):
            for index, weight in self._postings.get(term, ()):
                scores[index] += self._idf[term] * weight
        return sorted(scores, key=lambda i: (-scores[i], i))[:n]


def fuse(rankings: Sequence[Sequence[T]], c: int = 60) -> list[tuple[T, float]]:
    """Merge rankings with reciprocal rank fusion.

    Only positions are used, because BM25 and cosine scores are on different scales. The
    score is 1.0 for an item that every ranking puts first.
    """
    scores: dict[T, float] = defaultdict(float)
    for ranking in rankings:
        for position, item in enumerate(ranking):
            scores[item] += (c + 1) / (c + 1 + position) / len(rankings)
    return sorted(scores.items(), key=lambda pair: -pair[1])


@lru_cache(maxsize=1)
def get_reranker():
    """Load the cross-encoder once per process."""
    from sentence_transformers import CrossEncoder

    return CrossEncoder(get_settings().reranker_model, device="cpu", max_length=512)


def rerank(query: str, texts: Sequence[str]) -> list[float]:
    """Score each text from 0 to 1 by reading it together with the query.

    More accurate than comparing embeddings, but too slow to run on every document.
    """
    if not texts:
        return []
    import torch

    scores = get_reranker().predict(
        [(query, text) for text in texts], activation_fn=torch.nn.Sigmoid()
    )
    return [float(score) for score in scores]
