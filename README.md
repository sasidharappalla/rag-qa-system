# DocuQuery

[![CI](https://github.com/sasidharappalla/rag-qa-system/actions/workflows/ci.yml/badge.svg)](https://github.com/sasidharappalla/rag-qa-system/actions/workflows/ci.yml)

Ask questions about your PDFs and get answers with the exact passages they came from. Search quality is measured on a public benchmark, not assumed.

- **Hybrid search.** Vector search finds paraphrases, and BM25 finds exact names, codes, and numbers. Merging them ranked results 6.5% better than vector search alone.
- **Grounded answers.** The model may answer only from the retrieved passages, and must say so when they don't contain the answer.
- **Any provider.** Claude and OpenAI are interchangeable. A built-in mock runs everything without an API key.
- **Ready to deploy.** Docker, a Helm chart, and Terraform for Azure Kubernetes, with health probes, Prometheus metrics, and JSON logs.

## Search quality

Measured on [BEIR SciFact](https://github.com/beir-cellar/beir): 300 scientific claims searched against 5,183 abstracts, through the app's own retrieval code.

| Mode | nDCG@10 | Recall@10 | MRR@10 | Latency p50 | Latency p95 |
|---|---|---|---|---|---|
| Vector search only | 0.645 | 0.783 | 0.605 | 3 ms | 4 ms |
| **Hybrid (default)** | **0.687** | **0.836** | **0.644** | 8 ms | 11 ms |
| Hybrid + reranking | 0.697 | 0.831 | 0.663 | 301 ms | 312 ms |

Hybrid search ranks 6.5% better than vector search alone for about 4 ms more. A cross-encoder adds another 1.4%, but takes 40 times as long on a CPU, so it is available and not the default. Set `RETRIEVAL_MODE` to `dense`, `hybrid`, or `rerank` to choose.

These numbers cover finding the right passages, not the quality of the written answers. `GET /evaluate` scores answers for faithfulness with a model as the judge, using a small set of 20 questions, and it needs an API key.

Run `python -m eval.benchmark` to reproduce the table (about 3 minutes on an Apple M5 Pro, no API key). Raw results are in [eval/scifact_results.json](eval/scifact_results.json).

## How it works

```mermaid
flowchart LR
    pdf([PDF]) --> chunk[Extract and chunk] --> embed[Embed] --> chroma[(ChromaDB)]
    question([Question]) --> vector[Vector search]
    question --> bm25[BM25 keyword search]
    chroma --> vector
    chroma --> bm25
    vector --> fuse[Merge by rank]
    bm25 --> fuse
    fuse --> rerank[Rerank, optional]
    rerank --> llm[Claude or OpenAI] --> answer([Answer with sources])
```

BM25 and vector scores are on different scales, so results are merged by position with reciprocal rank fusion. PostgreSQL stores document status and a log of every query.

## Run it

You need Python 3.11+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

export DATABASE_URL="sqlite:///./docuquery.db" LLM_PROVIDER=mock DEPENDENCY_HEALTH_CHECKS=false
uvicorn app.main:app
```

```bash
python -m scripts.generate_samples        # makes three sample PDFs
curl -F "file=@data/sample/sample1_acme_handbook.pdf" localhost:8000/documents
curl "localhost:8000/search?q=parental+leave"
```

For real answers, copy `.env.example` to `.env`, set `LLM_PROVIDER` and its API key, and call `POST /query`. `docker compose up --build` runs the full stack with PostgreSQL.

| Endpoint | Purpose |
|---|---|
| `POST /documents` | Upload and index a PDF |
| `POST /query` | Answer a question, with sources |
| `GET /search?q=` | Return matching passages only |
| `GET /evaluate` | Score answers on the evaluation set |
| `GET /metrics`, `GET /health`, `GET /docs` | Metrics, health check, API reference |

## Tests

```bash
pytest tests app/tests
ruff check app eval tests
```

## Limitations

- The BM25 index is held in memory and rebuilt when chunks are added. That suits thousands of passages. A larger collection needs a search engine such as OpenSearch.
- SciFact is one dataset of scientific text. Results on contracts or manuals may differ.
- Scanned PDFs without a text layer aren't supported.

See [docs/deployment.md](docs/deployment.md) for Docker, Kubernetes, and Terraform, and [IMPLEMENTATION.md](IMPLEMENTATION.md) for deployment decisions.
