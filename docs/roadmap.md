# ResolveAI delivery roadmap

Each module builds on the previous ones. Acceptance criteria are planned checks. Record the actual commands, results and unresolved issues in the end-of-module report.

| Module | Scope and handoff | Acceptance criteria |
| --- | --- | --- |
| 0. Project foundation | Project rules, initial README, Git exclusions, architecture and first-push guide | All six requested files exist. Relative links resolve. Representative secrets and generated artifacts are ignored and example configuration and lockfiles can be tracked. The user can stage exactly the six files. Publishing is performed and verified by the user. |
| 1. Service skeleton and testbed | Bootstrap typed Python services, configuration, Docker Compose and local health endpoints. Create checkout, inventory and payment services plus a seeded workload runner and expiring fault scenarios. | Compose starts from a clean checkout using documented commands and placeholder-based configuration. Healthy requests cross real service boundaries. Each supported fault has an observable effect and recovers within its declared deadline. Unit and integration tests cover baseline, fault and recovery. |
| 2. Persistent testbed and telemetry | Add a private gateway, order and payment chain with PostgreSQL, OpenTelemetry and Prometheus. Generate labelled datasets automatically from verified seeded scenarios. | Correlate requests across logs and spans, inspect per-service metric intervals and confirm faults recover. Validate order and payment replay and keep training labels outside the inference dataset. |
| 3. Telemetry ingestion and processing | Normalize JSONL, Prometheus and OTLP data into separate log, metric and span tables. Add batch receipts, retention and filtered APIs. | A real testbed request is queryable in PostgreSQL, exact replays preserve counts, and invalid items produce sanitized dead letters. |
| 4. Automated anomaly detection | Add scripted generation, preprocessing, CPU training, validation, evaluation, artifact publication and backend inference. Emit durable incidents from versioned scores. | The workflow runs without manual datasets or notebooks. Fixed seeds, run-level splits and versioned feature schemas are recorded. Produce held-out metrics and a baseline comparison. The backend automatically loads a compatible artifact and exposes an actionable status for absent or incompatible artifacts. Replaying a score preserves incident consistency. |
| 5. Knowledge and retrieval | Ingest versioned runbooks and historical incidents through worker jobs, index lexical and vector representations, and rerank with a cross-encoder. | Supported libraries obtain pinned model revisions during bootstrap. Queries return versioned source locations. Re-ingestion of the same input does not duplicate chunks. Scope filters apply to both searches. Evaluate retrieval with fixed relevance labels and report keyword, vector, fused and reranked results. |
| 6. Stateful investigation and diagnosis | Add LangGraph checkpoints, scoped read tools, NetworkX ranking, claim verification, citations and provider adapters with visible cloud, local and offline modes. | A controlled incident produces a pollable investigation with scoped, resolvable citations. Interruption and retry preserve state. Missing or contradictory evidence yields an insufficient-evidence outcome when warranted. Tool and query limits are tested with untrusted input. Offline runs make no external calls; run a cloud and local provider smoke check with configured providers. |
| 7. Operator dashboard and remediation review | Build the incident list and details, dependency view, evidence panel and authorized review flow in Next.js. Add review concurrency control and audit history. | Playwright covers the incident-to-evidence-to-review path and loading, empty and failure states. Unauthorized reviews are denied, concurrent decisions cannot commit twice, and an approval records human intent without invoking infrastructure changes. |
| 8. Evaluation, security and delivery | Add reproducible end-to-end evaluation, Langfuse tracing, operational checks, Docker documentation and GitHub Actions for lint, types, tests and builds. | A clean checkout can reproduce the documented offline demo and evaluation. Detection, retrieval, citation support and diagnosis metrics include sample sizes and failure cases. CI verifies locked installs and unit, integration and browser tests. Audit, redaction and provider settings are documented. Disclose any real-provider evaluation blocked by unavailable credentials or hardware. |

## Reproducibility

Module 1 provides the Compose entry points in the [README](../README.md). Module 2 provides quick and benchmark dataset generation in the [testbed guide](testbed.md). Module 3 provides ingestion and query commands in the [telemetry guide](telemetry.md). Module 4 provides CPU training, held-out evaluation and scheduled inference in the [ML guide](ml.md). Module 5 will introduce model bootstrap and retrieval evaluation. Module 8 will consolidate end-to-end evaluation.

Keep a small set of synthetic test fixtures in source control and write generated data, trained models and evaluation outputs under the ignored directories described in [the architecture](architecture.md) and [.gitignore](../.gitignore). Keep metric results tied to an evaluation manifest. Choose quality thresholds on validation data and freeze them before held-out scoring.

## Interview topics by milestone

| Modules | Concepts |
| --- | --- |
| 0–2 | Git snapshots and upstream tracking, service boundaries, distributed trace propagation, telemetry cardinality and schema migrations |
| 3 | Batch idempotency, dead letters, UTC normalization, keyset pagination and retention indexes |
| 4–5 | Run-level data leakage, anomaly detection, threshold selection, classical information retrieval, vector search and cross-encoder tradeoffs |
| 6–7 | Graph direction and symptom propagation, checkpoints, evidence provenance, claim support, idempotency and human authorization |
| 8 | Reproducible evaluations, provider drift, continuous integration and operational observability |
