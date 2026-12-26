"""Async HTTP API v2.0.0: SSE Streaming, Redis Cache, Rate Limit, Citation Verification & Logs."""

import asyncio
import json
import subprocess
import time

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.ask import answer, stream_answer
from app.cache import _get_redis, clear_query_cache, get_cached_answer, set_cached_answer
from app.citations import verify_citations
from app.github import clone
from app.indexer import index_repo
from app.middleware import (
    RATE_LIMIT_REQUESTS,
    RATE_LIMIT_WINDOW_SEC,
    ObservabilityAndRateLimitMiddleware,
)

MAX_CHUNKS = 1500

app = FastAPI(
    title="Ask the Repo API",
    description="AST-Chunked Codebase RAG Backend with Qdrant, Gemini, SSE Streaming, Redis Cache & Citation Verification",
    version="3.0.0",
)

app.add_middleware(ObservabilityAndRateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    k: int = Field(default=8, ge=1, le=20)


class IndexRequest(BaseModel):
    repo_url: str = Field(..., min_length=10)


def _sync_clone_and_index(repo_url: str) -> int:
    with clone(repo_url) as (path, base_url):
        return index_repo(path, base_url=base_url, max_chunks=MAX_CHUNKS)


@app.get("/")
async def root():
    return {
        "status": "ok",
        "service": "ask-the-repo",
        "version": "2.0.0",
        "features": ["ast-rag", "sse-stream", "redis-cache", "rate-limit", "citation-verifier"],
    }


@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.get("/stats")
async def stats():
    redis_connected = await asyncio.to_thread(lambda: _get_redis() is not None)
    return {
        "service": "ask-the-repo",
        "version": "2.0.0",
        "redis_cache_enabled": redis_connected,
        "citation_verification": True,
        "rate_limit": {
            "max_requests": RATE_LIMIT_REQUESTS,
            "window_seconds": RATE_LIMIT_WINDOW_SEC,
        },
        "max_chunks_per_repo": MAX_CHUNKS,
    }


@app.post("/index")
async def index_endpoint(req: IndexRequest):
    start = time.perf_counter()
    try:
        n = await asyncio.to_thread(_sync_clone_and_index, req.repo_url)
        cleared = await asyncio.to_thread(clear_query_cache)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise HTTPException(
            status_code=400,
            detail="Could not clone the repo. Is it public and is the URL correct?",
        )
    latency_ms = round((time.perf_counter() - start) * 1000, 2)
    return {
        "status": "indexed",
        "repo": req.repo_url,
        "chunks": n,
        "cache_keys_cleared": cleared,
        "latency_ms": latency_ms,
    }


@app.post("/ask")
async def ask_endpoint(req: AskRequest):
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="question is empty")
    start = time.perf_counter()
    try:
        cached = await asyncio.to_thread(get_cached_answer, req.question, req.k)
        if cached:
            cached["cached"] = True
            if "citation_metrics" not in cached:
                cached["citation_metrics"] = verify_citations(
                    cached.get("answer", ""), cached.get("sources", [])
                )
            cached["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
            return cached

        result = await asyncio.to_thread(answer, req.question, req.k)
        result["citation_metrics"] = verify_citations(
            result.get("answer", ""), result.get("sources", [])
        )
        await asyncio.to_thread(set_cached_answer, req.question, req.k, result)
        result["cached"] = False
        result["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
        return result
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Could not answer: {e}")


@app.post("/ask/stream")
async def ask_stream_endpoint(req: AskRequest):
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="question is empty")

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def worker():
            sources_snapshot = []
            tokens_acc = []
            try:
                for event in stream_answer(req.question, req.k):
                    if event.get("type") == "sources":
                        sources_snapshot = event.get("sources", [])
                    elif event.get("type") == "token":
                        tokens_acc.append(event.get("text", ""))
                    elif event.get("type") == "done":
                        event["citation_metrics"] = verify_citations(
                            "".join(tokens_acc), sources_snapshot
                        )
                    loop.call_soon_threadsafe(queue.put_nowait, event)
            except Exception as e:
                loop.call_soon_threadsafe(
                    queue.put_nowait, {"type": "error", "detail": str(e)}
                )
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        loop.run_in_executor(None, worker)

        while True:
            item = await queue.get()
            if item is None:
                break
            yield f"data: {json.dumps(item)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# --- v3.0.0: Multi-Repo Cross-Service AST Graph & MCP Server ---
from typing import Any, Dict, List
from pydantic import BaseModel
from app.multi_repo_graph import build_cross_repo_graph
from app.mcp_server import handle_mcp_request


class RepoInput(BaseModel):
    repo_name: str
    files: Dict[str, str]


class MultiRepoGraphRequest(BaseModel):
    repos: List[RepoInput]


@app.post("/v3/multi-repo/graph")
async def multi_repo_ast_graph(req: MultiRepoGraphRequest):
    return build_cross_repo_graph([r.model_dump() for r in req.repos])


@app.post("/mcp")
async def mcp_jsonrpc_endpoint(payload: Dict[str, Any]):
    return handle_mcp_request(payload)
