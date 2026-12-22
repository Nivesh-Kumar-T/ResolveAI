# ResolveAI generated telemetry dataset card

## Summary and provenance

ResolveAI creates its core dataset itself using local seeded requests against its gateway, order and payment services. Scenarios include healthy periods and controlled database, latency, timeout, outage, invalid response, bounded saturation, cascade and simultaneous failures. Data is generated at runtime; no manually downloaded research dataset is required.

Each episode produces application requests, JSON structured logs, OpenTelemetry spans and Prometheus-derived metric intervals. Timestamps and measured request outcomes come from the run. Seeds, intended fault types, controller start/expiry/recovery times and labels are stored separately under `data/generated/ground-truth/<dataset_id>/`. Inference telemetry is under `data/generated/inference/<dataset_id>/`. The API, workers, dashboard and investigation agent do not mount the ground-truth folder.

## Recorded sample

The saved full benchmark dataset `e53f83fc-45b4-439a-95a6-5d6314ef79ef` contains 108 episodes, 2,592 requests, 7,536 logs, 19,056 spans and 972 metric intervals. The 12 seed groups produce chronological train/validation/test groups of 63/18/27 episodes. Dataset manifests record row counts, generation settings and hashes.

The Module 14 live quick smoke generated dataset `2e71a2d4-a671-4954-8f55-5ba8fe57f4e6`: 15 episodes, 360 requests, 1,044 logs, 2,688 spans and 135 intervals. It was ingested into a local database with 4,986 inserted records and zero duplicates or rejects. These files and local database contents are generated review artifacts and remain ignored by Git.

## Intended use

Development, software testing and educational evaluation of anomaly detection, retrieval and incident investigation. It must not be presented as representative production telemetry or as a population benchmark.

## Processing and labels

Fault labels are derived from the scenario runner's private controller timeline and held apart from inference signal files. Severity is derived from measured gateway impact. Evaluation-only stress fixtures such as missing metrics, contradictory evidence and malicious markers are labeled as fixtures, not ordinary telemetry.

## Known bias and limitations

- Only three services and deliberately implemented fault types are represented.
- Seeds, request patterns, timing and recovery are controlled and repetitive.
- Episodes are not independent when generated from a shared seed; split logic keeps seed groups together.
- Short healthy windows cannot establish low false-alert rates.
- Retrieval relevance questions are initially generated from headings and remain provisional pending human review.
- Ground truth reflects testbed controller intent and measured behavior, not external incident truth.
- Generated logs and traces may have project-specific fields not found in third-party systems.

## Licensing and retention

Application-authored testbed code and project runbooks are provided under this repository's license. The dataset has no external source. Keep locally generated data, ground truth, private review reports and database state outside Git. Delete generated files only when no evaluation or model artifact depends on them.

## Reproduction

```powershell
docker compose --profile testbed run --build --rm scenario --mode quick
docker compose --profile testbed --profile tools run --rm scenario --mode quick --ingest
```

The first command publishes a quick dataset. The second runs a local scenario matrix and imports inference signals; label files remain outside the API/worker context. See [testbed](testbed.md), [telemetry](telemetry.md) and [evaluation](evaluation.md).
