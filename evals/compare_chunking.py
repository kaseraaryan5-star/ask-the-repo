"""Compare chunking strategies on golden questions with latency and MRR."""

import argparse
import json
import statistics
import time

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from app import code_chunker, naive_chunker
from app.indexer import get_model


def build(chunks):
    client = QdrantClient(":memory:")
    client.create_collection(
        "c", vectors_config=VectorParams(size=384, distance=Distance.COSINE)
    )
    vecs = get_model().encode([c["text"] for c in chunks], show_progress_bar=False)
    client.upsert(
        "c",
        [
            PointStruct(id=i, vector=v.tolist(), payload=c)
            for i, (c, v) in enumerate(zip(chunks, vecs))
        ],
    )
    return client


def evaluate(client, cases, targets, k=5):
    model = get_model()
    top1 = top3 = topk = 0
    rr = 0.0
    latencies_ms = []

    for case in cases:
        spans = [targets[e] for e in case["expected"] if e in targets]
        if not spans:
            continue
        t0 = time.perf_counter()
        qvec = model.encode(case["q"]).tolist()
        hits = client.query_points("c", query=qvec, limit=k).points
        latencies_ms.append((time.perf_counter() - t0) * 1000)

        rank = None
        for i, h in enumerate(hits, start=1):
            p = h.payload
            if any(
                p["file"] == f and p["start_line"] <= end and s <= p["end_line"]
                for f, s, end in spans
            ):
                rank = i
                break

        top1 += rank == 1
        top3 += rank is not None and rank <= 3
        topk += rank is not None
        rr += 1 / rank if rank else 0

    n = len(latencies_ms)
    lat_sorted = sorted(latencies_ms)
    p50 = statistics.median(lat_sorted) if lat_sorted else 0.0
    p95 = lat_sorted[min(int(0.95 * n), n - 1)] if lat_sorted else 0.0
    return n, top1 / n, top3 / n, topk / n, rr / n, p50, p95


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", help="Path to repository to evaluate")
    parser.add_argument(
        "--dataset", default="evals/golden.json", help="Path to golden JSON file"
    )
    args = parser.parse_args()

    cases = json.load(open(args.dataset, encoding="utf-8"))
    ast_chunks = code_chunker.chunk_repo(args.repo)
    targets = {
        f"{c['file']}::{c['symbol']}": (c["file"], c["start_line"], c["end_line"])
        for c in ast_chunks
    }
    naive_chunks = naive_chunker.chunk_repo(args.repo)

    missing = [
        e for c in cases for e in c["expected"] if e not in targets
    ]
    if missing:
        print(f"[WARN] {len(missing)} expected target(s) not found in AST chunks.\n")

    print("| Strategy | Chunks | Eval N | Top-1 | Top-3 | Top-5 | MRR | p50 (ms) | p95 (ms) |")
    print("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for name, chunks in [
        ("AST (function-level)", ast_chunks),
        ("Fixed 1000 chars", naive_chunks),
    ]:
        n, t1, t3, t5, mrr, p50, p95 = evaluate(build(chunks), cases, targets, k=5)
        print(
            f"| {name} | {len(chunks)} | {n} | {t1:.1%} | {t3:.1%} | {t5:.1%} "
            f"| {mrr:.3f} | {p50:.1f} | {p95:.1f} |"
        )
