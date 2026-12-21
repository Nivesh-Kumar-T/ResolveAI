# ResolveAI architecture

This document describes the target design and tracks the implemented foundation by module.

## Module 1 implementation

- FastAPI creates the SQLAlchemy pool and Redis client inside its lifespan. The liveness route is independent of these connections. Readiness runs a pgvector query and a Redis ping concurrently with a deadline and at most one in-flight check per dependency. `GET /api/v1/status` returns the service name and API version.
- Compose starts PostgreSQL and Redis, runs an Alembic migration to enable `vector`, then starts the API and a JSON-only Celery worker. The PostgreSQL volume persists across restarts. Application-domain tables arrive with their owning modules.
- Next.js renders both dashboard routes with a server-side, uncached call to `/health/ready`. The UI distinguishes an unreachable API from a responding API with unavailable dependencies.

## Module 2 implementation

- The private gateway forwards to Order Service, which calls the simulated Payment Service and persists order state in a dedicated PostgreSQL volume. Payment and order UUID constraints keep retries safe.
- OpenTelemetry records request, downstream and database spans. Prometheus scrapes the SDK-exported counters, gauges and histograms. The local span and request-log files share correlation and trace IDs.
- A seeded runner measures counter deltas around baseline, fault and recovery windows and publishes correlated JSONL signals. Scenario labels, seeds and fault-control timelines live in a separate runner-only mount. See the [testbed guide](testbed.md).

## Module 3 implementation

- A dedicated ingestion layer accepts JSONL, Prometheus query responses, and Collector-compatible OTLP/HTTP. It normalizes UTC timestamps, removes sensitive fields, and writes separate PostgreSQL log, metric and trace rows.
- Ingestion uses one transaction for the batch receipt, signal rows and sanitized dead letters. Unique identities make replays safe. A private network connects the application API, Collector, and inference-only importer.
- The telemetry API supports filtered, cursor-paginated queries and receipt statistics. The retention command applies per-signal policies. See the [telemetry guide](telemetry.md).

## Module 4 implementation

- The offline CPU pipeline generates paced testbed episodes when needed, extracts trailing service windows, and compares static thresholds, rolling MAD, and a healthy-only Isolation Forest on chronological episode groups.
- Versioned JSON tree artifacts and preprocessing are verified before an atomic promotion. Deployment mounts exclude the training reports and ground truth. Validation chooses settings and the held-out split produces metrics and plots.
- Celery Beat schedules database-backed scoring. A watermark and unique service/window key make replays safe. PostgreSQL groups adjacent anomalies by dependency family. The versioned API exposes model status, anomalies, and incidents. See the [ML guide](ml.md).

## Module 7 implementation

- A dedicated investigation queue runs a LangGraph state machine over scoped incident
  telemetry. Conditional edges collect additional trace evidence before verification.
- PostgreSQL stores typed application-level state checkpoints and read reservations.
  Worker recovery resumes from the saved next node, with a shared incident identity and
  a session advisory lock to prevent concurrent execution.
- Explicit operational evidence rules rank database errors, downstream failures,
  availability and latency hypotheses. A configured local or cloud LLM can select among
  the evidence-derived candidates. Source and excerpt verification precede the structured
  report. See the [investigation guide](investigation.md).

See the [infrastructure guide](../infra/README.md) for local configuration and verification.

## Components and ownership

| Component | Owns | Main inputs and outputs |
| --- | --- | --- |
| Microservice testbed | A gateway calling Order Service, simulated Payment Service, a seeded workload runner and isolated fault controllers | Seeded workloads and expiring faults produce measured telemetry and an observed fault timeline. |
| Telemetry | OpenTelemetry SDK, a local JSONL exporter, Prometheus scraping and offline dataset collection | Spans and logs join by request correlation. Prometheus serves metric queries. The runner records service, run, signal time and native identifiers for offline processing. |
| Detection and ML | Feature extraction, dataset generation, CPU training, evaluation and inference | Prometheus windows and normalized events yield an ordered feature vector. Inference writes versioned scores and opens or updates incidents through the incident service. |
| Knowledge | Approved runbooks and resolved historical incidents, ingestion, chunking, embedding and retrieval | Source revisions produce searchable chunks with stable locations. Retrieval returns ranked candidates with their source and revision IDs. |
| Investigation | LangGraph state, bounded read tools, NetworkX topology, diagnosis and citation verification | An incident window and accessible evidence produce ranked hypotheses, cited findings and optional remediation proposals. |
| API and workers | FastAPI, SQLAlchemy, Alembic, Celery and Redis | FastAPI validates requests and reads durable state. Workers perform ingestion, inference and investigations. PostgreSQL is the application source of truth. |
| Operator dashboard and observability | Next.js, TypeScript, Tailwind CSS, shadcn/ui and Langfuse | The dashboard reads incident timelines, dependencies, evidence and review state. Redacted LLM traces carry investigation IDs, prompt and model versions, latency and token usage where available. |

Begin with one modular Python application for API, worker tasks and ML entry points. Run the instrumented testbed services as separate processes or containers to preserve real network boundaries. Use Linux containers for Celery on Windows hosts. Use Redis as the broker and keep lifecycle state in PostgreSQL. Prometheus retains metric series. PostgreSQL stores bounded metric snapshots when they are needed as durable evidence.

## Data flow and algorithms

### Telemetry and detection

1. An automated runner starts a seeded workload with baseline, bounded fault and recovery phases and records actual fault start and end times. An expiring fault configuration restores healthy behavior after a timeout. Each run has a unique ID. Propagate trace context between services and attach the run ID to logs, spans and manifests. Scrape service request counters and duration histograms with bounded labels. Attribute metric windows by environment, service and manifest timestamps and run one scenario at a time per environment.
2. Normalize times to UTC and assemble fixed windows by environment and service. Extract request rate, error ratio, duration percentiles, log error counts and failed span counts. Use a versioned window definition and explicit missingness. Keep no-traffic windows distinguishable from missing telemetry. Use the same extractor in training and inference.
3. Split data by entire scenario run before fitting preprocessing. Keep a held-out test set. Derive labels from the observed fault timeline and record how mixed or recovery windows are handled. Train a scikit-learn Isolation Forest on healthy training windows, fit the alert threshold on validation runs, and compare against a simple rule-based baseline. Report window-level precision, recall, F1 and PR-AUC where the labels permit, plus scenario-level detection delay and healthy false alarms. Keep scenario IDs, fault labels and controller events out of features and live evidence used for scored evaluation.
4. Save the fitted pipeline with a manifest containing data hash, schema version, dependency versions, seed, threshold and scores. Publish an artifact only after its files and metadata are complete. The backend loads the configured artifact on startup after checking schema and checksum. Use artifacts produced by the trusted local pipeline. When the configured artifact is missing or incompatible, expose a clear detector status while leaving incident reads available. Merge adjacent alerted windows for the same active incident using a defined correlation key and replay-safe writes.

### Retrieval and investigation

1. Normalize approved sources and split text by section into bounded chunks. Record location, checksum, source revision and access scope. Download pinned embedding and cross-encoder revisions through Sentence Transformers. Store vectors with one embedding revision and dimension per index. Reindex a new revision before making it active.
2. Apply the caller's scope to both PostgreSQL full-text and pgvector cosine searches before ranking. Fuse the two ranked lists using reciprocal rank fusion, which gives each result a contribution based on its rank in each list. Rerank a bounded candidate set with a cross-encoder. For evaluation, freeze the corpus by incident time so the answer to a held-out current incident cannot enter its retrieved history.
3. The graph gathers evidence, proposes hypotheses, ranks candidates, verifies claim support and publishes a result or an insufficient-evidence outcome. Its typed state stores the incident window, workflow version, accessible evidence IDs, a graph snapshot, hypotheses, verification results and remaining budget. Persist LangGraph checkpoints by investigation ID and resume retries from durable state. Read tools accept service, time and row bounds and enforce access checks server-side. [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
4. Build an incident-scoped NetworkX directed graph from matching trace and parent span identifiers across services. Rank suspects using onset order, error concentration, trace observations, dependency reachability and retrieved runbook relevance. Compare a suspected failing callee's timing to symptoms in its callers and record conflicting signals. Freeze scoring weights before held-out evaluation. Graph scores rank hypotheses and carry no calibrated probability claim.
5. Validate each claim's cited evidence IDs against stored, authorized records. Check relevant dates, locations and excerpts, then assess whether the evidence supports the claim. Record contradictions and unresolved claims separately. Exact reference checks validate provenance. Support checks require their own evaluation against independently labeled examples. An uncertain result can include supported observations and an explicit insufficient-evidence diagnosis.
6. Store any remediation proposal for authenticated human review. A reviewer can approve or reject and must give a rationale. Approval records a decision for the operator. Fault control is available only to the isolated testbed runner. Investigation has no shell or infrastructure mutation tools.

## Storage design

Use UTC `timestamptz`, UUIDs for application entities, stable external IDs for trace correlation and environment scope on data access. Alembic owns application schema changes. Keep large raw telemetry exports and trained artifacts outside Git.

| Data owner | Tables and key fields | Constraints and access paths |
| --- | --- | --- |
| Testbed and topology | `services(id, environment, name)`, `scenario_runs(id, environment, seed, started_at, fault_started_at, fault_ended_at, ended_at, manifest)`, `dependency_edges(caller_id, callee_id, first_seen_at, last_seen_at)` | Unique environment and service name. Edge references must share an environment. Restrict labels and controller manifests to training and evaluation. |
| Telemetry | `log_events(id, source_event_id, service_id, run_id, occurred_at, trace_id, body, attributes)`, `spans(trace_id, span_id, parent_span_id, service_id, run_id, started_at, ended_at, status, attributes)`, `feature_windows(id, service_id, start_at, end_at, schema_version, features, quality)` | Unique log source ID within source service, primary span key `(trace_id, span_id)`, unique service window per feature schema. Index service and time plus log trace ID. |
| Detection | `model_artifacts(id, version, schema_version, uri, checksum, status, manifest)`, `anomaly_scores(window_id, model_id, score, threshold, is_anomalous)`, `incidents(id, environment, correlation_key, first_seen_at, last_seen_at, status)`, `incident_scores(incident_id, window_id, model_id)` | Unique model version and window/model pair. Partial unique index for an active correlation key within an environment. Join incident scores to feature windows for affected services and alert history. |
| Knowledge | `documents(id, source_key, scope)`, `document_revisions(id, document_id, checksum, observed_at)`, `chunks(id, revision_id, ordinal, locator, text, search_vector)`, `chunk_embeddings(chunk_id, embedding_revision, embedding)`, `document_jobs(id, scope, status, revision_id, error_code)` | Deduplicate by document and checksum. Uniquely order chunks per revision. Persist accepted upload payloads privately until processed. Use GIN on `tsvector` and a pgvector cosine index for a fixed embedding revision and dimension when evaluation warrants it. Start with exact vector search for the small corpus. [PostgreSQL text-search indexes](https://www.postgresql.org/docs/current/textsearch-indexes.html) |
| Investigation | `investigations(id, incident_id, status, mode, workflow_version, created_at)`, LangGraph checkpoints, `evidence(id, investigation_id, source_type, source_key, locator, checksum, snapshot, observed_at)`, `hypotheses(id, investigation_id, rank, rationale)`, `claims(id, investigation_id, hypothesis_id, text, verification_status)`, `claim_citations(claim_id, evidence_id)` | Index runs by incident and creation time. Require citations to refer to evidence from the same investigation. Store bounded, redacted snapshots and original source coordinates for durable citations. |
| Review and delivery | `ml_incidents.lifecycle_state`, `review_version`, `history_job_id`, `incident_audit_events(id, incident_id, version, timestamp, actor, action, from_state, to_state, details)` | Lock the incident and check the review version before applying a permitted transition. Persist the audit event atomically. Database triggers reject audit mutation. Reviewed reports enter the operational knowledge base via a durable indexing job. |

## HTTP API contracts

Use versioned JSON endpoints under `/api/v1` and generate OpenAPI from typed models. IDs are strings, timestamps use RFC 3339 UTC, and status fields are enums. List endpoints take an opaque cursor and return `{items, next_cursor}`. Order incidents by their original detection time and ID. Authenticate operator and worker calls, check environment and document scope, and enforce reviewer permission for review operations.

| Method and path | Request | Success response |
| --- | --- | --- |
| `GET /health/live`, `GET /health/ready` | None | `200` with status. Readiness reports component availability, including a degraded detector for a missing artifact, and returns `503` if required request-serving dependencies are unavailable. |
| `GET /api/v1/incidents` | Optional `environment`, `status`, `cursor`, `limit` | `200` incident summaries with a cursor. |
| `GET /api/v1/incidents/{incident_id}/topology` | Incident ID | `200` observed nodes, edges, ranked candidates, missing telemetry and limitations. |
| `GET /api/v1/incidents/{incident_id}` | Incident ID | `200` incident metadata, affected services and investigation summaries with IDs and statuses. |
| `POST /api/v1/documents` | Authorized operator uploads Markdown or plain text with `source_key` and `scope` | `202 {job_id, status}` after durable acceptance. |
| `GET /api/v1/document-jobs/{job_id}` | Job ID | `200 {job_id, status, revision_id, error_code}`. Result fields can be null while processing. |
| `POST /api/v1/incidents/{incident_id}/investigations` | `Idempotency-Key` header. Server selects the configured provider mode. | `202 {investigation_id, status, mode}` and a `Location` header for polling. |
| `GET /api/v1/investigations/{investigation_id}` | Investigation ID | `200` status and mode, with hypotheses, verified claim citations, unresolved questions and proposal IDs when available. |
| `GET /api/v1/investigations/{investigation_id}/evidence/{evidence_id}` | Investigation and evidence IDs | `200` source type, timestamp, locator and redacted excerpt, with metric query bounds where applicable. |
| `GET /api/v1/incidents/{incident_id}/report` | Reviewer bearer credential | `200` structured report and review version. |
| `GET /api/v1/incidents/{incident_id}/report/export` | Format JSON or Markdown | `200` downloadable report. |
| `POST /api/v1/incidents/{incident_id}/reviews` | Typed action, rationale, expected review version, action-specific fields | `200` audit event and lifecycle state. Competing decisions return `409`. |
| `GET /api/v1/incidents/{incident_id}/audit` | Reviewer identity and pagination | `200` append-only audit events. |
| `POST /api/v1/incidents/{incident_id}/history-index` | Reviewer identity, expected version and rationale | `202` durable historical report indexing job. |

Investigations progress from `queued` to `running` to `completed` or `failed`. A completed investigation has an outcome of `diagnosed` or `insufficient_evidence`. Return the original response for a matching idempotency key and request. A reused key with different input returns `409`. Error responses use `{code, message, request_id}` with field details for validation errors. Use `401` for absent authentication, `403` for denied operations, `404` for missing or out-of-scope resource IDs, and `422` for invalid inputs.

Incident lifecycle is distinct from detector inactivity and supports DETECTED, INVESTIGATING, REVIEW_REQUIRED, ACKNOWLEDGED, RESOLVED and CLOSED. The [incident review guide](incident-review.md) specifies transitions, named reviewer credentials and frozen evaluation corpus rules.

Module 10 adds a server-side, allowlisted Next.js proxy for API calls and SSE, a read-only dashboard aggregate API, metadata-safe document preview, and a separate testbed demo controller. The controller is attached to a private frontend control network and the isolated testbed; no shell or container socket is provided. Evaluation summaries are read from allowlisted saved files in the frontend server only. See [dashboard contracts](dashboard.md).

## Runtime compatibility and trust boundaries

- Adopt Python 3.12 and Node.js 24 LTS as initial runtime targets. Next.js documents a Node.js 20.9 minimum. Celery documents that it does not support native Windows, and Sentence Transformers lists PyTorch and Transformers prerequisites. Validate the selected direct and transitive versions together on Linux containers and CI as each dependency is introduced. Pin runtime images and package versions, commit resolved lockfiles and verify a clean locked install. [Python 3.12 documentation](https://docs.python.org/3.12/) · [Node.js release support](https://nodejs.org/en/about/previous-releases) · [Next.js runtime requirements](https://nextjs.org/docs/app/getting-started/installation) · [Celery platform support](https://docs.celeryq.dev/en/stable/getting-started/introduction.html) · [Sentence Transformers installation](https://sbert.net/docs/installation.html) · [FastAPI version guidance](https://fastapi.tiangolo.com/deployment/versions/)
- Select `cloud`, `local` or `offline` in server configuration. Cloud and local modes use configurable, authenticated provider adapters. Offline uses deterministic fixtures for workflow tests, with zero external calls and a visible mode label. Persist the mode and model revision with results. Surface provider errors and allow explicit retries.
- Treat telemetry, retrieved text and model output as untrusted. Validate tool calls against typed allowlists, enforce access outside the prompt, redact sensitive values before persistence or external export, and cap prompt size, step count, query scope and provider time. LLM observability should capture metadata by default and keep sensitive content out of Langfuse.

## Evaluation and release checks

Keep datasets, corpus snapshots, seeds, prompts, provider settings, code and artifact hashes in reproducible evaluation manifests. Measure retrieval with Recall@k and MRR against relevance judgments and compare keyword, vector, fused and reranked variants. Measure diagnosis with root-cause top-k accuracy, citation resolution and claim support against independently labeled examples. Report insufficient-evidence cases, unsafe tool attempts, latency, token usage where available, sample sizes and failure cases. Treat offline workflow tests and real-provider quality runs as distinct evidence. See the [roadmap](roadmap.md) for acceptance criteria.

Module 11 adds a host-side evaluator that generates testbed episodes, fits benchmark-only ML artifacts and executes the real LangGraph workflow with episode-scoped replay tools. The evaluator owns case selection and performs the label join after predictions complete. Labels, stress-fixture assignments and human review records remain in the training-only ground-truth directory. The canonical corpus is constrained by its existing source and checksum allowlist. The dashboard reads numeric aggregate benchmark summaries from its read-only reports mount; raw predictions, benchmark models and held-out labels remain outside that mount. See the [evaluation guide](evaluation.md).
