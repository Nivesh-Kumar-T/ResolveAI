# Performance and reliability measurements

Measured locally with an isolated PostgreSQL/pgvector and Redis deployment on Windows, December 21, 2026. CPU BGE embeddings, 30 serial warmed V1 retrieval requests against the canonical corpus, query `payment timeout database connection`, retrieval-result cache disabled. Only the embedding cache was enabled in the after measurement.

| Measurement | Before | After |
| --- | ---: | ---: |
| Retrieval p50 | 46.08 ms | 18.80 ms |
| Retrieval p95 | 66.41 ms | 30.83 ms |
| Metric query execution (single EXPLAIN ANALYZE sample) | 1.327 ms | 0.188 ms |

The metric query filtered payment service and `resolveai_interval_healthy`, sorted newest first, and limited to 100 rows. The database contained 9,036 normalized metric rows from 972 actual telemetry intervals. Before migration 0009 the timestamp index scan removed 2,675 rows by filtering and used 660 shared buffer hits. After migration the composite service/name/timestamp index supplied both filters and used 101 shared hits and 3 reads. The new partial SERVER span index supports topology queries. These are small local measurements, subject to cache state and machine load; they do not estimate production throughput or general query speed. Ranking stability was checked during the after run.

The bounded readiness HTTP load check sent 40 requests with concurrency 4 against real PostgreSQL and Redis. All 40 returned HTTP 200, with p50 20.70 ms and p95 118.92 ms.

A separate worker recovery test submitted an explicitly labelled test incident to the isolated Celery worker, held a trace-table lock and terminated the worker after checkpoint 4 recorded a reserved tool call. After restart the investigation completed, a `resumed` event was persisted and one interrupted tool call was recorded. The test did not change a production deployment.

```powershell
$env:PYTHONPATH = 'backend;.'
uv run --locked --project backend python scripts/performance.py --no-embedding-cache
uv run --locked --project backend python scripts/performance.py --embedding-cache
uv run --locked --project backend python scripts/load_test.py --url http://127.0.0.1:8000 --endpoint /health/ready --requests 40 --concurrency 4
```

Run the retrieval measurement after seeding the canonical evaluation corpus. Scripts save local JSON under `reports/generated/performance/`. The original before/after measurements and query plans are generated artifacts. The current database migration already includes the index, so replaying embedding measurements does not reproduce the original pre-migration query plan.

The embedding cache uses a bounded LRU keyed by normalized query content and model revision. Retrieval results additionally depend on query filters and the versioned corpus fingerprint. Indexing and deletion change that fingerprint. Benchmark cache bypass disables both caches unless the embedding cache is explicitly enabled. Embeddings are generated in batches of 16. Retrieval and LLM concurrency are bounded, and investigation tools retain their permits until work completes even after a caller timeout. Database connections, statement time and lock waits are bounded. Worker dispatch uses a short Redis reservation alongside durable database locks/checkpoints. Workers acknowledge late and retry transient database failures within a fixed budget. This limits duplicate execution; it is not a distributed exactly-once guarantee.
