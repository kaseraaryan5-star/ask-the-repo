"""PostgreSQL + pgvector Hybrid Search (Dense Cosine + Lexical RRF) Module."""
from __future__ import annotations

import math
import re
from typing import Any, Dict, List

PGVECTOR_SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS code_chunks (
    chunk_id TEXT PRIMARY KEY,
    repo_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    symbol_name TEXT NOT NULL,
    start_line INT NOT NULL,
    end_line INT NOT NULL,
    content TEXT NOT NULL,
    embedding vector(768),
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(symbol_name, '') || ' ' || coalesce(content, ''))) STORED
);

CREATE INDEX IF NOT EXISTS idx_code_chunks_embedding ON code_chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_code_chunks_tsv ON code_chunks USING gin (tsv);
""".strip()

def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na > 1e-9 and nb > 1e-9 else 0.0

def _lexical_overlap_score(query: str, text: str) -> float:
    q_terms = set(re.findall(r"[a-zA-Z0-9_]{2,}", (query or "").lower()))
    if not q_terms:
        return 0.0
    t_terms = set(re.findall(r"[a-zA-Z0-9_]{2,}", (text or "").lower()))
    return len(q_terms & t_terms) / len(q_terms)

def reciprocal_rank_fusion(
    query: str,
    query_embedding: List[float],
    chunks: List[Dict[str, Any]],
    rrf_k: int = 60,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """Combine dense pgvector cosine ranking and sparse lexical ranking via Reciprocal Rank Fusion."""
    if not chunks:
        return []

    dense_scored = sorted(
        chunks,
        key=lambda c: _cosine_similarity(query_embedding, c.get("embedding", [])),
        reverse=True,
    )
    sparse_scored = sorted(
        chunks,
        key=lambda c: _lexical_overlap_score(query, f"{c.get('symbol_name', '')} {c.get('content', '')}"),
        reverse=True,
    )

    dense_rank = {c["chunk_id"]: idx + 1 for idx, c in enumerate(dense_scored)}
    sparse_rank = {c["chunk_id"]: idx + 1 for idx, c in enumerate(sparse_scored)}

    fused: List[Dict[str, Any]] = []
    for c in chunks:
        cid = c["chunk_id"]
        score = (1.0 / (rrf_k + dense_rank[cid])) + (1.0 / (rrf_k + sparse_rank[cid]))
        fused.append(
            {
                "chunk_id": cid,
                "file_path": c.get("file_path", ""),
                "symbol_name": c.get("symbol_name", ""),
                "start_line": c.get("start_line", 1),
                "end_line": c.get("end_line", 1),
                "rrf_score": round(score, 6),
                "dense_rank": dense_rank[cid],
                "sparse_rank": sparse_rank[cid],
            }
        )

    fused.sort(key=lambda x: x["rrf_score"], reverse=True)
    return fused[:top_k]
