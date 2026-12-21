"""Measure warmed CPU retrieval latency on an already indexed canonical corpus."""
import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from app.database import build_engine
from app.rag_retrieval import RetrievalQuery, Retriever
from app.settings import Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embedding-cache", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--requests", type=int, default=30, choices=range(1, 101))
    args = parser.parse_args()
    settings = Settings()
    engine = build_engine(settings)
    try:
        retriever = Retriever(engine, settings)
        query = RetrievalQuery(query="payment timeout database connection", strategy="v1", evaluation_only=True)
        def retrieve():
            return retriever.retrieve(query, use_cache=False, use_embedding_cache=args.embedding_cache)
        warm = retrieve()
        if not warm["hits"]:
            raise SystemExit("Index the canonical evaluation corpus before measuring.")
        expected = [hit["chunk_id"] for hit in warm["hits"]]
        times = []
        for _ in range(args.requests):
            started = perf_counter()
            result = retrieve()
            times.append((perf_counter() - started)*1000)
            if [hit["chunk_id"] for hit in result["hits"]] != expected:
                raise RuntimeError("Retrieval ranking changed during the measurement")
        output = {"embedding_cache": args.embedding_cache, "requests": len(times), "p50_ms": median(times),
                  "p95_ms": sorted(times)[min(len(times)-1, int(len(times)*.95))], "samples_ms": times}
        path = Path("reports/generated/performance") / f"replay-{args.embedding_cache}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(output, indent=2), encoding="utf-8")
        print(json.dumps(output, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

