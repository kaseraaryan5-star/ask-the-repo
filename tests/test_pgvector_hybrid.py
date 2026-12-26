from app.pgvector_hybrid import PGVECTOR_SCHEMA_SQL, reciprocal_rank_fusion

def test_pgvector_schema_contains_hnsw_and_gin():
    assert "CREATE EXTENSION IF NOT EXISTS vector" in PGVECTOR_SCHEMA_SQL
    assert "vector_cosine_ops" in PGVECTOR_SCHEMA_SQL
    assert "USING gin (tsv)" in PGVECTOR_SCHEMA_SQL

def test_rrf_hybrid_fusion_ranks_exact_and_semantic_match_first():
    chunks = [
        {
            "chunk_id": "c1",
            "file_path": "app/cache.py",
            "symbol_name": "get_cached_answer",
            "start_line": 10,
            "end_line": 25,
            "content": "Fetch cached answer from Upstash Redis using SHA256 key.",
            "embedding": [0.9, 0.1, 0.0],
        },
        {
            "chunk_id": "c2",
            "file_path": "app/api.py",
            "symbol_name": "health_check",
            "start_line": 1,
            "end_line": 8,
            "content": "Return service health status.",
            "embedding": [0.1, 0.9, 0.0],
        },
    ]
    ranked = reciprocal_rank_fusion(
        query="Upstash Redis cached answer",
        query_embedding=[0.95, 0.05, 0.0],
        chunks=chunks,
        top_k=2,
    )
    assert ranked[0]["chunk_id"] == "c1"
    assert ranked[0]["dense_rank"] == 1
    assert ranked[0]["sparse_rank"] == 1
