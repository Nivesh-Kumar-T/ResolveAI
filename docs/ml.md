# Automated anomaly detection

Run from the repository root with Python 3.12 or 3.13, uv, and Docker Desktop in Linux container mode. The end-to-end command resolves the pinned CPU dependencies, reuses compatible generated data when present, and otherwise starts the private testbed to generate it. It builds windows, trains and evaluates the three detectors, verifies the serving artifact, and promotes the resulting Isolation Forest.

```powershell
uv run --locked --project backend python -m ml.pipeline --mode quick
```

The same command works in Bash. Quick mode uses three seeds and five scenario types, including healthy controls. Full mode uses six seeds, all eight scenario types, more traffic per phase, and a larger forest search.

```powershell
uv run --locked --project backend python -m ml.pipeline --mode full
uv run --locked --project backend python -m ml.pipeline --mode quick --force-data
```

## Run a stage independently

```powershell
uv run --locked --project backend python -m ml.pipeline --stage generate --mode quick
$datasetId = Read-Host 'Dataset UUID from the generator'
uv run --locked --project backend python -m ml.pipeline --stage features --dataset-id $datasetId --window-seconds 0.5 --stride-seconds 0.25
uv run --locked --project backend python -m ml.pipeline --stage train --dataset-id $datasetId --mode quick
$modelVersion = Read-Host 'Version printed by the training stage'
uv run --locked --project backend python -m ml.pipeline --stage evaluate --version $modelVersion
uv run --locked --project backend python -m ml.pipeline --stage verify
```

Training saves a version. Evaluation verifies the original dataset hashes, writes the held-out metrics and plots, and then promotes the version. The standalone feature export contains labels and belongs to the training directory.

## Features and evaluation

- Each service window contains completed request logs from `[end − width, end)`. Windows start on a UTC-aligned stride and require at least one completed request. Request count, HTTP error rate, mean, p95, and p99 latency use the observed completions. Timeout and error-log frequencies are per second of window width.
- CPU, memory, and database observations use the latest compatible sample inside the window. CPU requires a utilization gauge. Memory uses compatible byte gauges. Missing values remain null until imputation. The serving schema appends one missing indicator per feature and records the exact width and stride.
- Whole episodes and their contiguous seed groups stay in chronological train, validation, or test partitions. The forest and median imputer fit healthy controls from training. Ground truth labels windows retrospectively. Mixed-phase or out-of-phase completions are excluded from supervised scoring.
- The fixed baseline compares error rate to 25%, p95 to 300 ms, and timeouts to 0.5 per second. Rolling MAD uses preceding same-service windows, seeded by healthy training observations, with scale floors. The Isolation Forest's tree settings and both learned detectors' cutoffs are chosen on validation F1, with precision used to break ties. The held-out test set is used for the report.
- Incident recall measures whether an episode produced an alert on one of its fault-labelled windows. Healthy control episodes use their highest score. False alerts during baseline or recovery contribute to false alerts per hour. Window rates use healthy service-hours, and grouped alert rates use healthy system-hours. Overlapping exposure intervals count once. Delay is measured from fault activation to the earliest detected window end. Missed faults are counted separately. PR-AUC is average precision, and undefined metrics are recorded as null.

Serving files live in `artifacts/models/<version>/`. They contain tree arrays, preprocessing, a feature schema, and checksummed version metadata. The JSON scorer is checked against the fitted scikit-learn forest. Training configuration, a dataset manifest with content hashes, comparison state, test metrics, and both PNG plots live in `artifacts/training/<version>/`.

## Run scheduled inference

Start the API before ingesting fresh telemetry, then start the Celery Beat profile after the initial import. The API and worker mount only the read-only serving bundles. They resolve `current.json` automatically or use an explicit `ML_MODEL_VERSION`.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose up --build --wait api worker
docker compose --profile testbed run --build --rm scenario --fault timeout --requests 8 --phase-seconds 1 --seed 313 --ingest
docker compose --profile ml up --wait beat
```

By default Beat schedules a task every 15 seconds. The worker waits 30 seconds for late arrivals and scans up to 600 seconds of history. Allow at least one scheduler cycle after the grace period. Set `ML_INFERENCE_INTERVAL_SECONDS`, `ML_LATE_ARRIVAL_SECONDS`, `ML_LOOKBACK_SECONDS`, and `ML_INCIDENT_GAP_SECONDS` in `.env` to change these defaults. Use a single Beat instance per stack. Data arriving behind a committed watermark is outside the live detector's bounded scan.

```powershell
$api = 'http://localhost:8000/api/v1'
Invoke-RestMethod "$api/detector/status"
Invoke-RestMethod "$api/anomalies?limit=10"
Invoke-RestMethod "$api/incidents?limit=10"
docker compose exec -T worker python -m app.ml_tasks
```

Use the configured API port and bearer authorization if enabled. Detector status distinguishes ready, missing, and incompatible bundles. Healthy workloads can produce an empty anomaly list. A PostgreSQL transaction advances the watermark with the anomaly and incident writes. An advisory lock serializes workers, and a unique service/window key makes repeats safe. The known gateway, order, and payment chain shares an incident group. Other services have independent groups. Alerts within the gap update one incident row, and incidents close after silence.

## Tests and Git

```powershell
Push-Location backend
uv run --locked pytest -m "not integration and not smoke and not testbed and not telemetry and not ml_integration"
Pop-Location
docker compose --profile test run --build --rm -e RESOLVEAI_RUN_ML_INTEGRATION=1 smoke pytest -m ml_integration
```

Version the training source, feature definitions, dependency lock, migrations, and non-sensitive configuration. Datasets, labelled extracts, model versions, and caches can be large, change frequently, and contain sensitive material. Keep them in the ignored data, artifact, and cache directories. A selected aggregate benchmark summary can be committed after checking it contains no raw telemetry, per-episode labels, private identifiers, or credentials. Include the mode, configuration and dataset fingerprint so it can be reproduced.
