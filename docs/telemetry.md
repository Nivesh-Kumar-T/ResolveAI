# Telemetry ingestion and storage

Module 3 ingests testbed telemetry into the application PostgreSQL database. The testbed still publishes matching inference and training-only datasets. The standalone importer mounts only the inference directory. The scenario runner's optional upload reads only published inference files.

## Generate and ingest telemetry

Run from the repository root with Docker running in Linux container mode. Create the environment file if needed.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose up --build --wait api
docker compose --profile testbed run --build --rm scenario --mode quick --scenarios healthy timeout --requests 3 --seed 42 --ingest
```

In Bash use `test -f .env || cp .env.example .env` for the first line. The scenario prints the dataset UUID and ingestion receipts. Use the UUID to retry a published dataset. Exact batches return their existing receipts with `replayed: true`. Signal overlap across distinct batches counts as duplicates.

```powershell
$datasetId = Read-Host 'Paste the dataset UUID'
docker compose --profile testbed run --build --rm telemetry-import --dataset-id $datasetId
docker compose --profile testbed run --rm telemetry-import --prometheus
docker compose --profile testbed run --build --rm telemetry-check
```

The Prometheus command collects an instant-vector query for the testbed's `resolveai_*` metrics. The integration test sends an actual order, imports the resulting application logs, forwards its spans through the Collector, and queries PostgreSQL-backed API results.

Start the Collector with `docker compose --profile testbed up --build --wait telemetry-collector`. Its private receiver is `http://telemetry-collector:4318`. The application also accepts the OTLP/HTTP signal routes on its configured loopback port.

## Ingestion contracts

| Input | HTTP endpoint | Behavior |
| --- | --- | --- |
| JSONL application logs | `POST /api/v1/telemetry/ingest/logs-jsonl` | UTC timestamps, severity, redacted messages, trace/span IDs and attributes |
| Module 2 span JSONL | `POST /api/v1/telemetry/ingest/traces-jsonl` | UTC start/end times, trace/span IDs, parent span, status, kind and correlation |
| Scenario metrics JSONL | `POST /api/v1/telemetry/ingest/intervals-jsonl` | Each measurement becomes a named sample. Interval end is the sample time and `window_start` is an attribute. |
| Prometheus HTTP API JSON | `POST /api/v1/telemetry/ingest/prometheus-json` | Numeric vector and matrix samples using Prometheus timestamps and labels |
| OTLP/HTTP JSON or Protobuf | `POST /v1/logs`, `POST /v1/metrics`, `POST /v1/traces` | Resource service names, log bodies, metric points and spans. Gzip is supported. Explicit histogram buckets are cumulative in storage. Exponential histograms and summaries retain count and sum. |

HTTP bodies and gzip expansion are limited to 1 MiB. Batches accept up to 500 input or normalized records and JSONL lines up to 64 KiB. Timestamps normalize to UTC at PostgreSQL's microsecond precision. Naive timestamps and nonfinite measurements are rejected. Validation bounds text, identifier lengths and attribute nesting.

One SQL transaction writes the batch receipt, accepted signals and dead letters. Exact batches share a SHA-256 receipt. Log identities use normalized content, metrics use series and timestamp, and spans use trace and span IDs. PostgreSQL unique constraints resolve concurrent duplicates. The first stored value wins for a repeated metric identity. Transient database failures retry up to three attempts with backoff. After exhaustion, HTTP 503 tells the caller to retry the same bytes.

Dead letters contain a batch ID, one-based record number with blank lines skipped, and a stable error code. Invalid envelopes use record number zero. Size and transport encoding checks take place before database writes. Raw rejected payloads are discarded. Redaction covers known credential keys, bearer/basic tokens, URL credentials, private keys, recognizable tokens, and email addresses. Recognized ground-truth metadata keys are removed recursively.

Local loopback usage can leave `TELEMETRY_API_TOKEN` empty. Configure a bearer token in `.env` for authenticated access. Production telemetry routes require a token. The Compose importers and Collector use the same credential.

## Query and retention

```powershell
$telemetry = 'http://localhost:8000/api/v1/telemetry'
Invoke-RestMethod "$telemetry/logs?service_name=gateway&severity=INFO&limit=5"
Invoke-RestMethod "$telemetry/metrics?metric_name=resolveai_interval_requests&limit=5"
Invoke-RestMethod "$telemetry/traces?service_name=payment&limit=5"
Invoke-RestMethod "$telemetry/stats?hours=24"
Invoke-RestMethod "$telemetry/errors?limit=5"
```

Use your configured `API_PORT`. When authentication is enabled, pass the bearer token using PowerShell's `-Headers` parameter. All signal routes accept `service_name`, `correlation_id`, `start` (inclusive), `end` (exclusive), `limit`, and `cursor`. Logs also accept `severity`, metrics accept `metric_name`, and spans accept `trace_id`. Use `next_cursor` with the same filters to continue. Stats summarize stored batch outcomes by adapter within the selected receipt interval. The error feed shows sanitized metadata.

```powershell
docker compose exec -T api python -m app.telemetry_cli prune
```

Run pruning manually or from a scheduler. Configure independent retention days in `.env` using the sample variables in `.env.example`. Pruning deletes old rows in bounded chunks. Batch receipts remain at least as long as their errors because errors reference them. Time, service and lookup indexes support filtering, pagination and pruning.

## Git and migrations

An Alembic revision is a versioned schema change. Module 3's revision defines the signal tables, indexes, receipts and dead letters. Commit revisions with the application so deployments and collaborators apply the same changes. Compose runs `alembic upgrade head` before the API starts. Store database rows in PostgreSQL volumes and backups. Keep volume contents, generated telemetry, local credentials and caches outside Git.
