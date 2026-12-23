"""Answer a question about a repo using retrieved code chunks, citing file:line."""

import os
import sys
import time

from dotenv import load_dotenv
from google import genai
from google.genai import errors

from app.indexer import search

load_dotenv()
MODELS = [
    m for m in (os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
                os.getenv("GEMINI_FALLBACK_MODEL"))
    if m
]
RETRYABLE = (429, 500, 503)

PROMPT = """You are a code assistant. Answer the question using ONLY the code chunks below.
Cite every claim like [file:start-end], using the exact ranges given.
If the chunks do not contain the answer, say you could not find it in the retrieved code.
Do not invent files or functions.

Code chunks:
{context}

Question: {question}
Answer:"""


def generate(prompt, retries=3):
    """Try each model in order; retry with backoff on overload/rate-limit errors."""
    client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])
    last_error = None
    for model in MODELS:
        for attempt in range(retries):
            try:
                return client.models.generate_content(model=model, contents=prompt).text
            except errors.APIError as e:
                last_error = e
                if e.code in RETRYABLE:
                    print(f"[{model}] error {e.code}, retry {attempt + 1}/{retries}...")
                    time.sleep(2 ** attempt)
                    continue
                raise
        print(f"[{model}] still failing, trying next model...")
    raise last_error


def generate_stream(prompt, retries=3):
    """Stream text chunks from Gemini with model fallback and retry."""
    client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])
    last_error = None
    for model in MODELS:
        for attempt in range(retries):
            try:
                for chunk in client.models.generate_content_stream(model=model, contents=prompt):
                    if chunk.text:
                        yield chunk.text
                return
            except errors.APIError as e:
                last_error = e
                if e.code in RETRYABLE:
                    print(f"[{model}] stream error {e.code}, retry {attempt + 1}/{retries}...")
                    time.sleep(2 ** attempt)
                    continue
                raise
        print(f"[{model}] stream still failing, trying next model...")
    raise last_error


def github_url(payload):
    """Permalink to the exact lines on GitHub (None for locally indexed repos)."""
    base = payload.get("base_url")
    if not base:
        return None
    return f"{base}/{payload['file']}#L{payload['start_line']}-L{payload['end_line']}"


def _format_hits(hits):
    context = "\n\n".join(
        f"[{h.payload['file']}:{h.payload['start_line']}-{h.payload['end_line']}] "
        f"{h.payload['symbol']}\n{h.payload['code']}"
        for h in hits
    )
    sources = [
        {
            "file": h.payload["file"],
            "start_line": h.payload["start_line"],
            "end_line": h.payload["end_line"],
            "symbol": h.payload["symbol"],
            "score": round(h.score, 3),
            "url": github_url(h.payload),
        }
        for h in hits
    ]
    return context, sources


def answer(question, k=5):
    hits = search(question, k=k)
    context, sources = _format_hits(hits)
    return {
        "answer": generate(PROMPT.format(context=context, question=question)),
        "sources": sources,
    }


def stream_answer(question, k=5):
    """Yield SSE-ready events: sources first, then token chunks, then done metrics."""
    start = time.perf_counter()
    hits = search(question, k=k)
    context, sources = _format_hits(hits)
    yield {"type": "sources", "sources": sources}

    first_token_ms = None
    for text_chunk in generate_stream(PROMPT.format(context=context, question=question)):
        if first_token_ms is None:
            first_token_ms = round((time.perf_counter() - start) * 1000, 2)
        yield {"type": "token", "text": text_chunk}

    total_ms = round((time.perf_counter() - start) * 1000, 2)
    yield {"type": "done", "ttft_ms": first_token_ms, "total_ms": total_ms}


def ask(question, k=5):
    return answer(question, k)["answer"]


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: python3 -m app.ask "your question"')
    else:
        result = answer(" ".join(sys.argv[1:]))
        print("\n--- Answer ---")
        print(result["answer"])
