"""Upstash Redis semantic/exact query caching for Ask the Repo."""

import hashlib
import json
import os
from typing import Optional

from dotenv import load_dotenv
from upstash_redis import Redis

load_dotenv()

CACHE_TTL_SECONDS = 86400  # 24 hours
CACHE_PREFIX = "askrepo:q:"


def _get_redis() -> Optional[Redis]:
    url = os.getenv("UPSTASH_REDIS_REST_URL")
    token = os.getenv("UPSTASH_REDIS_REST_TOKEN")
    if not url or not token:
        return None
    return Redis(url=url, token=token)


def _make_key(question: str, k: int) -> str:
    normalized = f"{question.strip().lower()}|k={k}"
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:24]
    return f"{CACHE_PREFIX}{digest}"


def get_cached_answer(question: str, k: int) -> Optional[dict]:
    client = _get_redis()
    if not client:
        return None
    try:
        raw = client.get(_make_key(question, k))
        if not raw:
            return None
        return json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return None


def set_cached_answer(question: str, k: int, payload: dict) -> None:
    client = _get_redis()
    if not client:
        return
    try:
        to_store = {k_key: v for k_key, v in payload.items() if k_key not in ("latency_ms", "cached")}
        client.set(_make_key(question, k), json.dumps(to_store), ex=CACHE_TTL_SECONDS)
    except Exception:
        pass


def clear_query_cache() -> int:
    client = _get_redis()
    if not client:
        return 0
    try:
        keys = client.keys(f"{CACHE_PREFIX}*")
        if keys:
            client.delete(*keys)
        return len(keys)
    except Exception:
        return 0
