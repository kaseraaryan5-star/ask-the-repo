# Ask the Repo

**Try it live:** https://aryan-ask-the-repo.streamlit.app/  
**Write-up:** https://aryankasera.hashnode.dev/how-i-built-ask-the-repo-ast-chunking-vs-fixed-size-chunking-for-code-rag

> The live demo runs on free hosting and Gemini's free tier. It may take ~30 seconds to wake up, and the Qdrant index is shared between visitors (indexing a new repo replaces the previous one).

[assets/demo.gif]

## Overview

Reading an unfamiliar codebase is slow, and an AI answer is hard to trust if you cannot verify it. **Ask the Repo** answers plain-English questions about Python codebases with `[file:start-end]` citations pinned to GitHub commit permalinks, verifies cited spans against retrieved chunks, streams answers over SSE, and exposes cross-repo AST analysis via a native **Model Context Protocol (MCP)** JSON-RPC 2.0 server.

## Retrieval Benchmark

### 50-Question Golden Eval (`ask-the-repo`)

Evaluated AST (function/class-level) chunking against fixed 1,000-character chunking on `evals/golden_ask_the_repo.json` (50 developer queries spanning every module in `app/`, `evals/`, and `streamlit_app.py`) using in-memory Qdrant and 384-dim `all-MiniLM-L6-v2` embeddings:

| Strategy | Chunks | Eval N | Top-1 | Top-3 | Top-5 | MRR | p50 (ms) | p95 (ms) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **AST (function-level)** | 78 | 50 | **58.0%** | **82.0%** | **86.0%** | **0.691** | 9.8 | 186.3* |
| Fixed 1000 chars | 79 | 50 | 32.0% | 66.0% | 82.0% | 0.511 | 8.9 | 9.8 |

- At virtually the same index size (**78 vs. 79 chunks**), AST chunking delivers **+26.0 pp Top-1 accuracy** (81% relative gain), **+16.0 pp Top-3**, **+4.0 pp Top-5**, and **+0.180 MRR**.
- *`p95` latency on the AST row includes first-query embedding warmup; steady-state retrieval latency (`p50`) is ~9–10 ms.*

### 17-Question Eval (`ai-content-extractor`)

Earlier benchmark on a smaller 27-chunk Python repo ([ai-content-extractor](https://github.com/kaseraaryan5-star/ai-content-extractor)) using `evals/golden.json`:

| Strategy | Chunks | Top-1 | Top-3 (Recall@3) | MRR |
| :--- | ---: | ---: | ---: | ---: |
| **AST (function-level)** | 27 | **71%** | **100%** | **0.84** |
| Fixed 1000 chars | 24 | 53% | 82% | 0.65 |

*(For the fixed-size baseline, a retrieved chunk counts as a hit if it overlaps the target function's line range.)*

Reproduce locally:

```bash
python -m evals.compare_chunking . --dataset evals/golden_ask_the_repo.json
python3 -m evals.run_eval                        # retrieval metrics on default eval
python3 -m evals.compare_chunking /path/to/repo  # AST vs fixed-size
```

## Architecture

```mermaid
flowchart TD
  subgraph Indexing
    A[GitHub URL] --> B[Clone & record commit] --> C[AST chunking] --> D[all-MiniLM-L6-v2 embeddings] --> E[(Qdrant)]
  end
  subgraph Answering
    Q[Question] --> K{Redis Cache?}
    K -- Hit --> H[Cached answer + citations]
    K -- Miss --> R[Embed] --> S[Retrieve top 8 chunks] --> G[Gemini] --> V[Verify citation spans] --> H
  end
  E --> S
```

- **Cloning & Permalinks (`app/github.py`):** `POST /index` clones a public GitHub repo and records its commit SHA so every permalink points at the exact indexed lines.
- **AST Chunking (`app/code_chunker.py`):** Python's `ast` module splits files into function, class, and method chunks with file path, symbol name, and decorator-aware line ranges. Chunks longer than 3,000 characters are split into overlapping parts.
- **Vector Indexing (`app/indexer.py`):** Each chunk is embedded with `sentence-transformers/all-MiniLM-L6-v2` (384-dim) and stored in Qdrant (embedded local mode, cosine distance) with deterministic IDs to prevent duplicates on re-index.
- **Hybrid Search Module (`app/pgvector_hybrid.py`):** Implements cosine similarity, lexical overlap scoring, and Reciprocal Rank Fusion (RRF) alongside pgvector HNSW/GIN schema support.
- **Grounded Answering & Reliability (`app/ask.py`, `app/citations.py`):** Prompts Gemini to answer strictly from retrieved chunks using `[file:start-end]` citations, verifies cited spans against retrieved chunks, retries with backoff on 429/500/503 errors, and falls back to a secondary model.

## Key Features (v2 & v3)

- **Async FastAPI (`app/api.py`):** Non-blocking `/index`, `/ask`, `/ask/stream`, `/stats`, `/health`, `/v3/multi-repo/graph`, and `/mcp` endpoints.
- **SSE Streaming (`POST /ask/stream`):** Real-time token streaming with `ttft_ms` latency tracking.
- **Upstash Redis Cache (`app/cache.py`):** Deterministic 24h TTL query caching with automatic invalidation on `/index`.
- **Citation Verification (`app/citations.py`):** Validates cited `[file:start-end]` spans to distinguish verified vs. hallucinated references.
- **Observability & Rate Limiting (`app/middleware.py`):** Sliding-window per-IP 429 rate limiting, `X-Request-ID` tracing, and structured JSON request logs.
- **Multi-Repo Cross-Service AST Graph (`POST /v3/multi-repo/graph`, `app/multi_repo_graph.py`):** Parses multiple Python services into AST nodes (`endpoint`, `function`, `class`) with exact `file:start_line-end_line` spans and resolves cross-service HTTP route edges (`@app.post(...)` ↔ outbound HTTP URL calls).
- **Native MCP Server (`POST /mcp`, `app/mcp_server.py`):** Exposes `build_multi_repo_graph` and `verify_citation_span` over standard JSON-RPC 2.0 (`initialize`, `tools/list`, `tools/call`) for Claude Code, Cursor, and Codex.

## Tech Stack

| Component | Technology |
| :--- | :--- |
| Language | Python 3.12+ |
| API & Streaming | FastAPI (async), Pydantic v2, SSE |
| Parsing & Graphs | Python `ast` module |
| Embeddings & Vector Store | `all-MiniLM-L6-v2` (384-dim), Qdrant, pgvector RRF hybrid module |
| Cache & Infra | Upstash Redis, Docker, Docker Compose |
| LLM & Agent Protocol | Google Gemini, JSON-RPC 2.0 (MCP) |
| Testing & UI | Pytest, GitHub Actions, Streamlit |

## Installation & Setup

```bash
git clone [https://github.com/kaseraaryan5-star/ask-the-repo](https://github.com/kaseraaryan5-star/ask-the-repo)
cd ask-the-repo
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set your API key in `.env` (model names are optional):

```env
GOOGLE_API_KEY=your-key-here
GEMINI_MODEL=your-primary-model
GEMINI_FALLBACK_MODEL=your-fallback-model
```

Run the **Streamlit app**:

```bash
streamlit run streamlit_app.py
```

Or run the **FastAPI server** (docs at `http://127.0.0.1:8000/docs`):

```bash
python3 -m uvicorn app.api:app --port 8000
```

Or run via **CLI** on a local folder (no GitHub permalinks in local mode):

```bash
python3 -m app.indexer index /path/to/python/repo
python3 -m app.ask "How does authentication work?"
```

> Local Qdrant data lives in `qdrant_data/`, and only one process can lock it at a time. Stop the API or Streamlit app before running the other, the indexer, or evals.

### Deploy on Streamlit Community Cloud

1. Push the repo and create a new app on `share.streamlit.io` with `streamlit_app.py` as the main file.
2. In Advanced settings, select Python 3.12 or 3.13 and configure Secrets:

```toml
GOOGLE_API_KEY = "your-key"
GEMINI_MODEL = "your-primary-model"
GEMINI_FALLBACK_MODEL = "your-fallback-model"
```

3. Reboot the app after updating secrets.

## API Quickstart

| Endpoint | Method | Purpose |
| :--- | :--- | :--- |
| `/index` | `POST` | Clone and index a public GitHub repo (replaces previous index) |
| `/ask` | `POST` | Answer a question with citations, verification metrics, and permalinks |
| `/ask/stream` | `POST` | Stream answer tokens over SSE with `ttft_ms` |
| `/v3/multi-repo/graph` | `POST` | Build cross-repository AST dependency graph |
| `/mcp` | `POST` | MCP JSON-RPC 2.0 endpoint (`initialize`, `tools/list`, `tools/call`) |
| `/stats` / `/health` | `GET` | Runtime stats and health check |

```bash
curl -X POST [http://127.0.0.1:8000/index](http://127.0.0.1:8000/index) \
  -H "Content-Type: application/json" \
  -d '{"repo_url": "[https://github.com/kaseraaryan5-star/ask-the-repo](https://github.com/kaseraaryan5-star/ask-the-repo)"}'

curl -X POST [http://127.0.0.1:8000/ask](http://127.0.0.1:8000/ask) \
  -H "Content-Type: application/json" \
  -d '{"question": "What does the github_url function do?", "k": 8}'
```

## Testing

Pytest suites cover AST chunking, API production behavior (caching, SSE, rate limiting, `X-Request-ID`), citation verification, pgvector hybrid RRF schema/fusion, multi-repo cross-service AST graph construction, and MCP tool invocation, running automatically on push/PR via GitHub Actions.

```bash
python -m pytest tests -q
```

## Limitations

- **Python only:** Non-Python files (such as Markdown READMEs) are not indexed, and module-level code is skipped when a file contains functions or classes.
- **Shared single-repo index:** The live demo indexes one committed GitHub repository at a time (shared across visitors) and rejects repos exceeding 1,500 chunks.
- **Test files included:** Test directories are currently indexed alongside source code and can appear in retrieved results.
- **Free-tier constraints:** The hosted demo depends on free hosting and Gemini's free tier, so cold starts and occasional 429/503 retries occur.
- **Small embedding model:** `all-MiniLM-L6-v2` can occasionally confuse similarly named functions at Top-1.

## Planned Improvements

- Add per-repository `repo_id` namespace isolation in Qdrant so multiple repos can coexist without overwriting each other
- Skip test folders (`tests/`, `*_test.py`) by default during indexing
- Warm up the embedding model before timing `p95` latency and benchmark larger multi-language repositories

## Project Layout

```text
streamlit_app.py                  Streamlit frontend (live demo)
app/api.py                        Async FastAPI routes (/index, /ask, /ask/stream, /v3/..., /mcp)
app/ask.py                        RAG prompt formatting, Gemini retry/fallback, SSE streaming, permalinks
app/cache.py                      Upstash Redis 24h TTL query cache & invalidation
app/citations.py                  Citation span verification (valid vs. hallucinated)
app/code_chunker.py               AST chunker with decorator-aware line ranges
app/github.py                     GitHub URL parser and shallow clone helper
app/indexer.py                    Embeddings, Qdrant storage, and semantic search
app/mcp_server.py                 JSON-RPC 2.0 MCP server
app/middleware.py                 Sliding-window rate limiting & structured JSON logs
app/multi_repo_graph.py           Cross-service AST graph builder
app/naive_chunker.py              Fixed 1,000-char baseline chunker
app/pgvector_hybrid.py            pgvector HNSW/GIN schema & RRF hybrid fusion helpers
evals/golden_ask_the_repo.json    50-question benchmark targeting ask-the-repo
evals/golden.json                 17-question baseline targeting ai-content-extractor
evals/compare_chunking.py         AST vs. fixed-size benchmark runner (Top-k, MRR, p50/p95)
evals/run_eval.py                 Retrieval evaluation script
tests/                            Pytest CI test suites (5 test files)
assets/demo.gif                   Demo recording
```

## Author

**Aryan Kasera** · [GitHub](https://github.com/kaseraaryan5-star) · [LinkedIn](https://linkedin.com/in/aryan-kasera-ai) · [Portfolio](https://aryan-kasera-ai.netlify.app)