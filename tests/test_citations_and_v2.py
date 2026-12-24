"""Automated tests for citation-to-chunk span verification and v2.0.0 API responses."""

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api import app
from app.citations import verify_citations
from app.middleware import _memory_buckets

client = TestClient(app)


def setup_function():
    _memory_buckets.clear()


def test_verify_citations_valid_and_hallucinated():
    sources = [
        {"file": "app/ask.py", "start_line": 50, "end_line": 65},
        {"file": "app/cache.py", "start_line": 1, "end_line": 30},
    ]
    text = (
        "The permalink builder lives in [app/ask.py:52-57] and caching is in [app/cache.py:5-15], "
        "while fake line [app/ask.py:900-910] is out of bounds."
    )
    metrics = verify_citations(text, sources)
    assert metrics["total_citations"] == 3
    assert metrics["verified_count"] == 2
    assert metrics["unverified_count"] == 1
    assert metrics["verified"] == ["app/ask.py:52-57", "app/cache.py:5-15"]
    assert metrics["unverified"] == ["app/ask.py:900-910"]
    assert metrics["citation_precision"] == 0.667


def test_ask_endpoint_includes_citation_metrics():
    fake_result = {
        "answer": "Cache lookup uses SHA-256 keys [app/cache.py:22-26].",
        "sources": [
            {
                "file": "app/cache.py",
                "start_line": 20,
                "end_line": 30,
                "symbol": "_make_key",
                "score": 0.89,
                "url": None,
            }
        ],
    }
    with (
        patch("app.api.get_cached_answer", return_value=None),
        patch("app.api.set_cached_answer"),
        patch("app.api.answer", return_value=fake_result),
    ):
        res = client.post("/ask", json={"question": "How are cache keys built?", "k": 5})
        assert res.status_code == 200
        data = res.json()
        assert data["citation_metrics"]["verified_count"] == 1
        assert data["citation_metrics"]["citation_precision"] == 1.0
