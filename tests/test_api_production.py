"""Automated tests for stats, Redis caching, SSE streaming, and rate limiting."""

import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api import app
from app.middleware import RATE_LIMIT_REQUESTS, _memory_buckets

client = TestClient(app)


def setup_function():
    _memory_buckets.clear()


def test_stats_and_request_id_header():
    res = client.get("/stats")
    assert res.status_code == 200
    assert "x-request-id" in res.headers
    body = res.json()
    assert body["version"] == "1.5.0"
    assert body["rate_limit"]["max_requests"] == RATE_LIMIT_REQUESTS


def test_ask_cache_miss_then_hit():
    fake_result = {
        "answer": "AST chunking parses functions and classes [app/chunker.py:1-20].",
        "sources": [{"file": "app/chunker.py", "start_line": 1, "end_line": 20, "symbol": "chunk", "score": 0.91, "url": None}],
    }
    store = {}

    def fake_get(q, k):
        return store.get((q, k))

    def fake_set(q, k, payload):
        store[(q, k)] = dict(payload)

    with (
        patch("app.api.get_cached_answer", side_effect=fake_get),
        patch("app.api.set_cached_answer", side_effect=fake_set),
        patch("app.api.answer", return_value=dict(fake_result)) as mock_answer,
    ):
        r1 = client.post("/ask", json={"question": "How does AST work?", "k": 5})
        assert r1.status_code == 200
        assert r1.json()["cached"] is False
        assert mock_answer.call_count == 1

        r2 = client.post("/ask", json={"question": "How does AST work?", "k": 5})
        assert r2.status_code == 200
        assert r2.json()["cached"] is True
        assert mock_answer.call_count == 1


def test_ask_stream_sse_events():
    fake_events = [
        {"type": "sources", "sources": []},
        {"type": "token", "text": "Hello "},
        {"type": "token", "text": "world"},
        {"type": "done", "ttft_ms": 12.5, "total_ms": 25.0},
    ]
    with patch("app.api.stream_answer", return_value=iter(fake_events)):
        res = client.post("/ask/stream", json={"question": "Stream test", "k": 3})
        assert res.status_code == 200
        lines = [ln for ln in res.text.strip().split("\n\n") if ln.startswith("data: ")]
        assert len(lines) == 4
        parsed = [json.loads(ln.removeprefix("data: ")) for ln in lines]
        assert parsed[0]["type"] == "sources"
        assert parsed[-1]["type"] == "done"


def test_rate_limiter_triggers_429():
    with (
        patch("app.middleware._get_redis", return_value=None),
        patch("app.api.get_cached_answer", return_value={"answer": "ok", "sources": []}),
    ):
        for _ in range(RATE_LIMIT_REQUESTS):
            r = client.post("/ask", json={"question": "ping", "k": 1})
            assert r.status_code == 200

        blocked = client.post("/ask", json={"question": "ping", "k": 1})
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
