"""Rate limiting (Upstash Redis with in-memory fallback) & structured JSON request logging."""

import json
import logging
import sys
import time
import uuid
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.cache import _get_redis

RATE_LIMIT_REQUESTS = 20  # max requests per window per IP
RATE_LIMIT_WINDOW_SEC = 60  # 1 minute window
PROTECTED_PATHS = {"/ask", "/ask/stream", "/index"}

_memory_buckets: dict[str, deque[float]] = defaultdict(deque)


def _setup_json_logger() -> logging.Logger:
    logger = logging.getLogger("ask_the_repo.api")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


json_logger = _setup_json_logger()


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _is_rate_limited(ip: str) -> tuple[bool, int]:
    """Return (is_limited, retry_after_seconds)."""
    client = _get_redis()
    if client:
        try:
            window_bucket = int(time.time() // RATE_LIMIT_WINDOW_SEC)
            key = f"askrepo:rl:{ip}:{window_bucket}"
            count = client.incr(key)
            if count == 1:
                client.expire(key, RATE_LIMIT_WINDOW_SEC)
            if count > RATE_LIMIT_REQUESTS:
                retry_after = RATE_LIMIT_WINDOW_SEC - int(time.time() % RATE_LIMIT_WINDOW_SEC)
                return True, max(retry_after, 1)
            return False, 0
        except Exception:
            pass

    # In-memory fallback when Redis is unavailable
    now = time.monotonic()
    bucket = _memory_buckets[ip]
    while bucket and (now - bucket[0]) > RATE_LIMIT_WINDOW_SEC:
        bucket.popleft()
    if len(bucket) >= RATE_LIMIT_REQUESTS:
        retry_after = int(RATE_LIMIT_WINDOW_SEC - (now - bucket[0])) + 1
        return True, max(retry_after, 1)
    bucket.append(now)
    return False, 0


class ObservabilityAndRateLimitMiddleware(BaseHTTPMiddleware):
    """Applies per-IP rate limiting on expensive endpoints and logs every request as JSON."""

    async def dispatch(self, request: Request, call_next):
        request_id = str(uuid.uuid4())[:8]
        start = time.perf_counter()
        ip = _client_ip(request)
        path = request.url.path

        if path in PROTECTED_PATHS:
            limited, retry_after = _is_rate_limited(ip)
            if limited:
                latency_ms = round((time.perf_counter() - start) * 1000, 2)
                json_logger.info(
                    json.dumps(
                        {
                            "event": "rate_limited",
                            "request_id": request_id,
                            "method": request.method,
                            "path": path,
                            "client_ip": ip,
                            "status_code": 429,
                            "retry_after_sec": retry_after,
                            "latency_ms": latency_ms,
                        }
                    )
                )
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": f"Rate limit exceeded ({RATE_LIMIT_REQUESTS} req/min). Retry in {retry_after}s."
                    },
                    headers={"Retry-After": str(retry_after), "X-Request-ID": request_id},
                )

        response = await call_next(request)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Request-ID"] = request_id

        json_logger.info(
            json.dumps(
                {
                    "event": "http_request",
                    "request_id": request_id,
                    "method": request.method,
                    "path": path,
                    "client_ip": ip,
                    "status_code": response.status_code,
                    "latency_ms": latency_ms,
                }
            )
        )
        return response
