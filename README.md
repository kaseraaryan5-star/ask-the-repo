# Ask the Repo

**Try it live:** https://aryan-ask-the-repo.streamlit.app/

**Write-up:** https://aryankasera.hashnode.dev/how-i-built-ask-the-repo-ast-chunking-vs-fixed-size-chunking-for-code-rag

> The demo runs on free hosting and Gemini's free tier. It may take about 30 seconds to wake up, and it may occasionally be busy. If it fails, try again in a minute. The index is shared between visitors; indexing a new repo replaces the previous one.

![Ask the Repo demo](assets/demo.gif)

## Problem Statement

Reading an unfamiliar codebase is slow, and an AI answer is hard to trust if you cannot check it. Ask the Repo answers plain-English questions about a Python codebase. Answers cite the lines they came from, such as `app/ask.py:52-57`, and every source has a GitHub permalink pinned to the indexed commit, so you can check the code yourself. Citations are written by the model and are not yet validated (see Limitations).

## Architecture Diagram

```mermaid
flowchart TD
  subgraph Indexing
    A[GitHub URL] --> B[Clone and record commit] --> C[AST chunking] --> D[all-MiniLM-L6-v2 embeddings] --> E[(Qdrant)]
  end
  subgraph Answering
    Q[Question] --> R[Embed] --> S[Retrieve top 8 chunks] --> G[Gemini] --> H[Answer with citations and permalinks]
  end
  E --> S
```

- **Cloning:** `POST /index` clones a public GitHub repo and records its commit, so every permalink points at the exact code that was indexed.
- **AST chunking:** Python's `ast` module splits each file into function, class and method chunks. Each chunk keeps its file, symbol name and line range. Chunks longer than 3000 characters are split into parts.
- **Indexing:** each chunk (path, docstring and code) is embedded and stored in Qdrant (embedded local mode, cosine distance). Chunk IDs are deterministic, so re-indexing never creates duplicates.
- **Answering:** Gemini is prompted to answer only from the retrieved chunks and to cite `[file:start-end]`. It is told to say so when the answer is not in them.
- **Reliability:** Gemini calls retry with backoff on 429/500/503 errors and fall back to a second model. The Streamlit app shows a short "try again" message instead of a raw error.

## Production Upgrades (v2.0.0)

- **Async FastAPI (`app/api.py`):** Non-blocking `/index`, `/ask`, `/ask/stream`, and `/stats` routes.
- **SSE Streaming (`POST /ask/stream`):** Real-time token streaming with `ttft_ms` latency metrics.
- **Upstash Redis Cache (`app/cache.py`):** 24h TTL query caching with auto-invalidation on `/index`.
- **Rate Limiting & JSON Logs (`app/middleware.py`):** Per-IP 429 protection and structured request logs (`X-Request-ID`).
- **Automated Pytest Suite (`tests/test_api_production.py`):** 10 passing unit tests for chunking, caching, SSE, and rate limits.

## Tech Stack

| Part | Choice |
|---|---|
| Language | Python |
| Chunking | `ast` module |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` (384-dim) |
| Vector store | Qdrant (embedded local mode) |
| LLM | Google Gemini |
| Interfaces | Streamlit app, FastAPI |

## Installation & Setup

```bash
git clone https://github.com/kaseraaryan5-star/ask-the-repo
cd ask-the-repo
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Add your Google API key to `.env`. The model names are optional:

```
GOOGLE_API_KEY=your-key-here
GEMINI_MODEL=your-primary-model
GEMINI_FALLBACK_MODEL=your-fallback-model
```

Start the Streamlit app:

```bash
streamlit run streamlit_app.py
```

Or start the API, then open http://127.0.0.1:8000/docs:

```bash
python3 -m uvicorn app.api:app --port 8000
```

Or use the command line on a local folder (no permalinks in this mode):

```bash
python3 -m app.indexer index /path/to/python/repo
python3 -m app.ask "How does authentication work?"
```

Qdrant data lives in `qdrant_data/`, and only one process can use it at a time. Stop the API or the Streamlit app before running the other, the indexer or the evals.

### Deploy on Streamlit Community Cloud

1. Push the repo, then create a new app on share.streamlit.io with `streamlit_app.py` as the main file.
2. In Advanced settings, pick Python 3.12 or 3.13 and add the secrets. `.env` is not pushed to GitHub, so set the model names here too, otherwise the app uses defaults.

```toml
GOOGLE_API_KEY = "your-key"
GEMINI_MODEL = "your-primary-model"
GEMINI_FALLBACK_MODEL = "your-fallback-model"
```

3. After changing secrets, reboot the app.

## Working Demo

1. Open the [live demo](https://aryan-ask-the-repo.streamlit.app/).
2. Paste a small public Python repo, for example `https://github.com/kennethreitz/records`, and click **Index repo**.
3. Ask: *What does the query method do?*
4. Click a source link to jump to the cited lines on GitHub.

### API example

| Endpoint | Body | Description |
|---|---|---|
| `POST /index` | `{"repo_url": "..."}` | Clone and index a public GitHub repo (replaces the previous one) |
| `POST /ask` | `{"question": "...", "k": 8}` | Answer with citations and permalinks. `k` is optional (default 8) |

```bash
curl -X POST http://127.0.0.1:8000/index \
  -H "Content-Type: application/json" \
  -d '{"repo_url": "https://github.com/kaseraaryan5-star/ask-the-repo"}'
# {"status": "indexed", "repo": "https://github.com/kaseraaryan5-star/ask-the-repo", "chunks": 27}

curl -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "What does the github_url function do?"}'
```

```json
{
  "answer": "The `github_url` function returns a permalink to the exact lines on GitHub, or `None` for locally indexed repos [app/ask.py:52-57].",
  "sources": [
    {
      "file": "app/ask.py",
      "start_line": 52,
      "end_line": 57,
      "symbol": "github_url",
      "score": 0.486,
      "url": "https://github.com/kaseraaryan5-star/ask-the-repo/blob/<commit>/app/ask.py#L52-L57"
    }
  ]
}
```

`sources` is shortened here; the API returns the top 8 retrieved chunks by default.

## Testing Instructions

Unit tests cover the AST chunker, and GitHub Actions runs them on every push and pull request. The rest of the app has no automated tests yet.

```bash
pip install pytest
python -m pytest tests -q
```

I spot-checked the app by hand on three public repos (Noggimigo, Records, Requests) with a question naming a function, a multi-file question and a question about something not in the code. These are a handful of manual checks, not an evaluation.

To run the retrieval evaluation yourself, see Evaluation Results below.

## Evaluation Results

17 hand-written questions, each with the correct chunk labelled in advance, run on a 27-chunk Python repo (my own [ai-content-extractor](https://github.com/kaseraaryan5-star/ai-content-extractor) project). A question counts as a hit when the right chunk is in the top results. Top-3 here is the same as Recall@3, since each question has one correct chunk.

| Chunking strategy | Chunks | Top-1 | Top-3 (Recall@3) | MRR |
|---|---|---|---|---|
| AST (function-level) | 27 | 71% | 100% | 0.84 |
| Fixed 1000 characters | 24 | 53% | 82% | 0.65 |

For the fixed-size baseline, a retrieved chunk counts as a hit if it overlaps the lines of the correct function, which is generous to the baseline.

Reproduce:

```bash
python3 -m evals.run_eval                        # retrieval metrics
python3 -m evals.compare_chunking /path/to/repo  # AST vs fixed-size
```

**Caveats:** the set is small (17 questions, 3 questions separate the two strategies), the repo is small, the labels are function-level (which suits AST chunking), and only one fixed-size setting was tried. Treat it as a first measurement, not a benchmark.

## Limitations

- Python only. Module-level code is skipped when a file contains functions or classes. Non-Python files such as the README are not indexed, so questions like "What does this project do?" often get "could not find".
- `/index` clones from GitHub, so it only sees committed code.
- One indexed repo at a time, shared by all visitors. Two people using the live demo at once can interfere with each other. Repos over 1500 chunks are rejected.
- Test files are indexed too, so they can show up among the sources.
- The live demo depends on free hosting and Gemini's free tier, so it can be asleep, busy or rate-limited.
- Comparison questions need chunks from several files. In testing, k=5 answered "could not find" while k=10 answered correctly, so the default is 8 and `k` can be raised per request.
- Citations come from the model, so it can occasionally cite a line range that was not retrieved or a malformed file path. Checking citations against retrieved chunks is not implemented yet.
- The embedding model is small; similarly named functions can be confused (visible in the top-1 misses in the eval).
- The evaluation is small, as described above.

## Future Improvements

- Validate that every citation matches a retrieved chunk, and measure citation correctness
- Skip test folders when indexing
- Larger evaluation on several bigger repositories (Recall@k, MRR) and measure retrieval latency; try a stronger embedding model and hybrid (BM25 + vector) retrieval
- Redis answer cache, async endpoint, Docker Compose, tests for the indexer and API

## Project Layout

```
streamlit_app.py           Streamlit frontend (live demo); calls the same functions as the API
app/github.py              clone a repo, parse URLs
app/code_chunker.py        AST chunking with line ranges
app/naive_chunker.py       fixed-size baseline for comparison
app/indexer.py             embeddings, Qdrant, semantic search
app/ask.py                 prompt, Gemini call, retry and fallback, permalinks
app/api.py                 FastAPI: POST /index, POST /ask
evals/golden.json          labelled questions
evals/run_eval.py          top-k accuracy and MRR
evals/compare_chunking.py  AST vs fixed-size
assets/demo.gif            demo recording used in this README
```

## Author

Aryan Kasera | [GitHub](https://github.com/kaseraaryan5-star) | [LinkedIn](https://linkedin.com/in/aryan-kasera-ai)

---

## 🔗 What's New in v3.0.0 (Multi-Repo Cross-Service AST Graph & Native MCP Server)

Single-file `grep` works well inside one repo, so **v3.0.0** focuses on where structural AST analysis shines most—**cross-repository microservice boundaries** and **agent tool interoperability**:

1. **Multi-Repo Cross-Service AST Graph (`POST /v3/multi-repo/graph` & `app/multi_repo_graph.py`):**
   - Parses multiple Python services simultaneously into AST nodes (`endpoint`, `function`, `class`) with exact `file:start_line-end_line` spans.
   - Resolves cross-repo HTTP route calls (`@app.post("/v1/...")` ↔ `httpx.post(...)`) and cross-service symbol invocations into verified directed edges.
2. **Native Model Context Protocol Server (`POST /mcp` & `app/mcp_server.py`):**
   - Exposes `build_multi_repo_graph` and `verify_citation_span` over standard JSON-RPC 2.0 (`initialize`, `tools/list`, `tools/call`) for **Claude Code**, **Cursor**, and **Codex**.
3. **12 Automated Pytest CI Checks (`tests/test_v3_multi_repo_and_mcp.py`):**
   - Deterministic regression tests covering cross-service route resolution and MCP tool invocation.
