# Testbed and dataset generation

The Compose `testbed` profile starts three FastAPI containers on an internal network. API Gateway forwards an order to Order Service, which persists a pending order, calls Payment Service and records the confirmed payment. Payment Service writes a simulated payment to PostgreSQL. The network has no published ports and the dedicated database volume is separate from the application database volume.

An order UUID is an idempotency key. PostgreSQL unique keys and conflict-safe inserts preserve the same payment identity on retries. The order transaction commits before calling Payment Service, which bounds connection hold time and lets a pending order be retried after a timeout. Reusing an order UUID for a different item or amount is rejected.

## Generate and verify datasets

From the repository root, with Docker running in Linux container mode and the local `.env` copied from `.env.example`, run these commands in PowerShell or Bash.

```powershell
docker compose --profile testbed run --build --rm scenario --mode quick
docker compose --profile testbed run --rm scenario --mode benchmark --seed 42 --seed 73
docker compose --profile testbed run --rm scenario --mode ai-benchmark
docker compose --profile testbed run --build --rm testbed-check
```

Quick uses one seed and six requests per phase. Benchmark defaults to three seeds and 24 requests per phase. Both modes default to all eight supported scenario classes. Each run verifies readiness, executes baseline, fault or healthy control, and recovery, and verifies the expected outcomes before publishing. The runner prints JSON progress to stderr and the dataset ID and row counts to stdout.

AI benchmark mode defaults to 12 distinct seeds, eight requests per phase and nine scenario classes (108 episodes), including simultaneous faults. It rotates supported targets for database, latency, outage and saturation faults, and stores a measured-impact severity label in the private episode labels. See [Module 11 evaluation](evaluation.md).

Use `--scenarios healthy database timeout` to select a subset, `--seed` repeatably to select seeds, or `--requests` to set requests per phase. Saturation and cascade use a minimum burst of four and eight requests respectively. The seed controls item selection and scenario order. IDs, timestamps, and durations are measured or generated at runtime.

Pass `--ingest` to upload the published inference files to the running application API. See the [telemetry guide](telemetry.md) for setup, retries, queries and retention.

```powershell
docker compose --profile testbed run --rm scenario --fault timeout --seed 42 --verify
```

| Scenario | Behavior |
| --- | --- |
| `healthy` | Three windows of healthy orders with no fault activated. |
| `database` | Order Service attempts a PostgreSQL connection to its own closed test socket. Gateway reports HTTP 503 and the database error counter increments. |
| `timeout` | Payment Service takes longer than Order Service’s client deadline. Gateway reports HTTP 504. |
| `latency` | Payment Service delays each request by 250 ms and still returns success. |
| `outage` | Payment Service declines work with HTTP 503. Its process and metrics endpoint stay available. |
| `invalid` | Payment Service sends a successful HTTP response with a malformed business payload. Order Service rejects it and Gateway reports HTTP 502. |
| `saturation` | Payment Service reduces its admission limit to two requests and holds each slot briefly. Excess requests return HTTP 503. |
| `cascade` | One slow Payment Service fault keeps Order Service admission slots occupied. The gateway observes dependency timeouts and order capacity failures. |
| `multiple` | Gateway latency and Payment Service outage are active at the same time. Checkout requests are delayed and return HTTP 503. This scenario is included by default in AI benchmark mode only. |

Controls exist only when `APP_ENV=test` and `TESTBED_LOCAL=1`. One fault can be active per controller. For ordinary scenarios the runner applies one fault per episode; the simultaneous scenario activates two distinct services. Recovery clears all activated faults in a `finally` block and each fault also expires automatically. Concurrent dataset runs share a lock so their fault and metric windows cannot overlap.

## Signals and data access

The OpenTelemetry SDK records server, downstream HTTP client, and PostgreSQL client spans. W3C trace context links their parentage and UUID correlation IDs join spans, structured JSON request logs, and generated client observations. The local JSONL span exporter writes to the testbed volume. Prometheus scrapes each service’s OpenTelemetry metrics. The runner reads those same endpoints before and after an interval so short phases have accurate counter deltas at their boundaries.

| Location | Contents |
| --- | --- |
| `data/generated/inference/<dataset_id>/requests.jsonl` | Client observations with time bounds, response status, correlation ID, and measured duration |
| `logs.jsonl` and `traces.jsonl` in the inference dataset | Service request events and parent-linked SDK spans filtered by generated correlation IDs |
| `metrics.jsonl` in the inference dataset | Per-service intervals with request and error counts, HTTP error rate, mean latency, health, and connection-pool observations where available |
| `manifest.json` in the inference dataset | Dataset ID, schema version and file row counts |
| `data/generated/ground-truth/<dataset_id>/` | Training-only manifest with seeds and requested scenarios, plus `episodes.jsonl` with the actual target, activation, expiry, recovery, and labelled phase intervals |

Join signals on opaque `run_id` and UTC timestamp windows. Error rate is `HTTP responses >= 400 / requests` for the interval. Zero-traffic intervals use null for rate and latency. Prometheus also exposes the latency histogram buckets. An inference manifest appears only when the paired training files have been written. The runner alone mounts ground truth. The API, frontend, worker, testbed services and Prometheus have no ground-truth mount.

## Recovery and cleanup

For a running testbed, clear the local controls and wait for recovery. `--no-deps` lets the recovery command enter the network even if a service is currently reporting an injected outage.

```powershell
docker compose --profile testbed run --rm --no-deps scenario --recover
docker compose --profile testbed logs --tail 30 gateway order payment
docker compose --profile testbed stop gateway order payment prometheus testbed-db
docker compose --profile testbed rm -f gateway order payment prometheus testbed-migrate testbed-db
```

Use `rm` after stopping if you want the stopped containers removed. The dedicated PostgreSQL and raw telemetry volumes persist. Restart by rerunning the generation command. Published output stays under the ignored `data/generated/` tree. Keep source, migrations, tests, Compose configuration and lockfiles in Git. Keep local credentials, database volumes, exported logs and generated datasets outside Git.
