# ResolveAI

ResolveAI is an evidence-grounded incident detection and investigation platform built around an instrumented three-service software testbed. It combines logs, metrics, distributed traces and versioned runbooks to surface anomalies, rank likely causes and give operators a report they can inspect and review.

ResolveAI is a portfolio and learning project, not a production incident-management product. Its benchmark data is generated locally by controlled testbed scenarios; its measured results and limitations are documented below.

## The problem

An operational alert often says that something is wrong without showing where the failure started or which evidence supports a diagnosis. ResolveAI gives a developer a repeatable environment in which to generate service failures, collect correlated telemetry, detect unusual behavior and compare investigation approaches against private scenario labels.

## Features

- FastAPI API, background workers, PostgreSQL with pgvector, Redis and Alembic migrations.
- Gateway, order and payment testbed services with seeded traffic and bounded local fault scenarios.
- Structured telemetry ingestion, correlation IDs and OpenTelemetry traces and metrics.
- CPU anomaly detection with static, rolling MAD and Isolation Forest comparisons.
- Versioned knowledge documents with embeddings, PostgreSQL full-text search, hybrid retrieval and CPU cross-encoder reranking.
- Bounded LangGraph investigations with typed read-only tools, evidence checks, topology-aware cause ranking and explicit unknown outcomes.
- Human review, lifecycle transitions, audit history and Markdown/JSON incident exports.
- Next.js dashboard for overview, monitoring, investigations, topology, knowledge, chat, evaluation and local demo control.
- Reproducible, offline-first benchmark commands and Docker/GitHub Actions workflows.

## Architecture

```mermaid
flowchart LR
  subgraph Testbed[Private local testbed]
    GW[API gateway] --> Order[Order service] --> Payment[Payment service]
    GW --> OTEL[OpenTelemetry Collector]
    Order --> OTEL
    Payment --> OTEL
    Prom[Prometheus] --> OTEL
  end
  OTEL --> Ingest[FastAPI telemetry ingestion]
  Ingest --> DB[(PostgreSQL + pgvector)]
  API[FastAPI REST API] --> DB
  API --> Redis[(Redis)]
  Redis --> Workers[Celery workers]
  Workers --> DB
  Workers --> ML[CPU anomaly model]
  Workers --> RAG[Dense + keyword + hybrid retrieval]
  Workers --> Agent[LangGraph investigation]
  Agent --> Topology[NetworkX observed dependency graph]
  UI[Next.js dashboard] --> API
  UI --> Stream[SSE chat and investigation events]
  Stream --> API
  Labels[Training-only scenario labels] -. evaluation only .-> Eval[Benchmark runner]
  DB --> Eval
```

Scenario labels and fault-controller timelines are kept in a separate training-only directory. API, workers, inference and the investigation agent do not mount or receive those labels.

## Technology

| Area | Main tools |
| --- | --- |
| Backend and storage | Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL, pgvector, Redis, Celery |
| ML and investigation | scikit-learn, Sentence Transformers, NetworkX, LangGraph |
| Telemetry | OpenTelemetry, Prometheus, structured JSON logs |
| Frontend | Next.js App Router, TypeScript, Tailwind CSS, Recharts, React Flow |
| Verification and operations | Pytest, Playwright, Docker Compose, GitHub Actions |

## Screenshots

These were captured by the Playwright browser against the running local ResolveAI application after smoke and integration checks. They show the small amount of telemetry produced during that local test session, along with explicit empty/unknown states where no matching data was available. No analytics were added for the screenshots.

| Overview, desktop | Topology, desktop |
| --- | --- |
| ![ResolveAI overview running locally](docs/screenshots/overview-desktop.png) | ![ResolveAI topology running locally](docs/screenshots/topology-desktop.png) |

| Overview, mobile | Topology, mobile |
| --- | --- |
| ![ResolveAI overview on mobile](docs/screenshots/overview-mobile.png) | ![ResolveAI topology on mobile](docs/screenshots/topology-mobile.png) |

## Quick start

Requirements: Docker Desktop with Linux containers and Compose v2, and Python 3.12 or newer on the host. The app itself runs in containers; host Node.js and `uv` are unnecessary for quick start.

From the repository root in PowerShell:

```powershell
python --version
docker version
docker compose version
python scripts/bootstrap.py
```

Bootstrap creates `.env` only if needed, generates local credentials without printing them, migrates PostgreSQL, reuses a compatible ML bundle or prepares and trains one, initializes the bundled knowledge base and pinned CPU models, starts services and checks readiness. The initial model cache download and fresh training take longer than later starts. Open `http://localhost:3000`; API docs are at `http://localhost:8000/docs`.

For the full isolated microservice testbed and observability profile:

```powershell
python scripts/bootstrap.py --full
```

Linux and macOS can run the same Python bootstrap commands. See [deployment and operations](docs/deployment.md) for environment configuration, profiles, backups, VM and HTTPS steps. Keep `.env` private.

## Demo walkthrough

1. Open **Overview** and check live backend health and the current incident state.
2. Open **Local demo control** in a local writable deployment, generate healthy traffic, then choose one supported fault scenario.
3. Inspect service-filtered logs, latency/error metrics and correlated distributed traces in **Live monitoring**.
4. Open the detected incident, start an investigation, and inspect the evidence, citations, topology signals and uncertainty.
5. Review or reject the recommendation. Approval records a human decision; it never runs an infrastructure command.
6. Open **Model evaluation** to inspect saved aggregate benchmark output and its limitations.

Fault controls are disabled in production and public read-only configuration. See [dashboard guide](docs/dashboard.md) and [testbed guide](docs/testbed.md).

## Automated data and provenance

The primary dataset is generated by ResolveAI's own gateway/order/payment testbed. Seeded workloads include healthy operation, database failure, downstream timeout, latency, outage, malformed response, bounded saturation, cascading failure and simultaneous fault episodes. Logs, metrics, requests and parent-linked spans are stored separately from labels. No external research dataset, notebook or Colab session is required.

The recorded full benchmark dataset has 108 generated episodes and 2,592 checkout requests. Its telemetry and ground-truth label files live under ignored `data/generated/inference/` and `data/generated/ground-truth/` paths. A smaller development quick set is generated automatically when no reusable compatible dataset is present. The knowledge corpus contains original project runbooks and an attributed PostgreSQL text-search summary with its license notice. See [dataset card](docs/dataset-card.md) and [knowledge provenance](docs/knowledge.md).

## ML method

Telemetry is grouped into configurable sliding windows by service. Features include request count, errors, latency percentiles, timeout/log frequencies and available resource/database signals. Missing values remain explicitly missing. Chronological seed-group splits keep related windows together; healthy-only Isolation Forest fitting and preprocessing are kept within training data, and validation selects settings before the test split is scored.

The benchmark compares static thresholds, rolling MAD and Isolation Forest at window and incident levels. Training is CPU-first and fully scripted. The current artifact manifest records its model version, feature schema, preprocessing and SHA-256 checksums. See the [model card](docs/model-card.md) and [ML guide](docs/ml.md).

## Retrieval and RAG

Documents are parsed, versioned and chunked with provenance before their pinned `BAAI/bge-small-en-v1.5` embeddings are stored in pgvector. PostgreSQL full-text search supplies the keyword path. The four retrieval modes are dense, keyword, reciprocal-rank hybrid and hybrid plus a pinned CPU cross-encoder. Context is bounded and duplicate chunks are removed. Answers include evidence excerpts and citations validated against retrieved chunk IDs; weak evidence produces an abstention. See [retrieval architecture](docs/retrieval.md).

## Investigation agent

LangGraph stores a typed checkpointed state and follows bounded triage, planning, read-only evidence collection, hypothesis ranking, evidence verification and report generation nodes. Tools are scoped to incident telemetry, service dependencies and approved knowledge retrieval. NetworkX topology scores contribute explainable ranking signals; they do not establish causation. The agent cannot call shell commands, access evaluation labels or change production systems. Missing or contradictory evidence can yield an explicit unknown diagnosis. See [agent architecture](docs/investigation.md) and [topology method](docs/topology.md).

## Measured benchmark snapshot

Results below come from the saved offline run `20261221T120713-5db29a4d`, using dataset `e53f83fc-45b4-439a-95a6-5d6314ef79ef`. It used 63 training, 18 validation and 27 held-out episodes, with additional explicitly labeled stress fixtures for diagnosis. Retrieval relevance labels are provisional and heading-generated.

| Detector on 1,233 held-out windows | Precision | Recall | F1 | PR-AUC |
| --- | ---: | ---: | ---: | ---: |
| Static | 1.000 | 0.748 | 0.856 | 0.915 |
| Rolling MAD | 1.000 | 0.842 | 0.914 | 0.919 |
| Isolation Forest | 1.000 | 0.535 | 0.697 | 0.710 |

Median detection delay was 0.349 s for static, 0.320 s for rolling MAD and 0.349 s for Isolation Forest. No false alert groups occurred during the short healthy exposure; that exposure is too small to estimate long-run false-alert reliability.

| Retrieval, 41 held-out provisional questions, K=5 | Recall@5 | MRR | nDCG | p95 latency |
| --- | ---: | ---: | ---: | ---: |
| Dense | 0.854 | 0.687 | 0.729 | 39.2 ms |
| Keyword | 1.000 | 0.927 | 0.946 | 15.0 ms |
| Hybrid RRF | 0.927 | 0.789 | 0.824 | 48.0 ms |
| Hybrid + reranking | 1.000 | 0.988 | 0.991 | 679.7 ms |

On 24 ordinary held-out fault episodes, rules localized Top-1 at 37.5% and the verified topology agent at 50.0%; Top-3 was 62.5% for rules and 50.0% for the verified topology agent. This version did not show an agent localization improvement from topology. The verified agent's citation precision proxy was 31.5%, evidence coverage 13.4% and unsupported claim rate 14.3%; these are deterministic signal-support proxies, not human semantic judgments.

| Ablation from verified topology agent | Top-1 | Top-3 | Abstention accuracy |
| --- | ---: | ---: | ---: |
| Full verified topology agent | 50.0% | 50.0% | 57.1% |
| Without reranking | 50.0% | 50.0% | 57.1% |
| Without query rewriting | 50.0% | 50.0% | 57.1% |
| Without topology | 50.0% | 50.0% | 57.1% |
| Without independent verification | 62.5% | 62.5% | 71.4% |

The verification ablation performed better on these localization scores, which is a reason to treat the current verifier and evidence-support policy as an area for further work. Full benchmark definitions, run identifiers, system latency, provider limitations and bias notes are in [evaluation docs](docs/evaluation.md). Offline runs do not score mock responses as LLM intelligence; provider-dependent methods are marked unavailable.

## Security and design trade-offs

- Local faults run only in the isolated testbed; production overlays disable demo routes and public mode is read-only.
- Authentication, role checks, rate limits, upload bounds, redaction, fixed query construction and audit events protect APIs and operator actions.
- Retrieved documents, logs, model output and tool results are untrusted data. Agent tools are typed and read-only.
- PostgreSQL and pgvector keep document metadata, full-text retrieval and embeddings together. Exact vector search is appropriate for the current small corpus; larger corpora may warrant a measured approximate index.
- Offline mode and generated data make the core workflow reproducible without an API key. CPU cross-encoder retrieval is slower than keyword/vector-only search.
- Human approval records intent but does not execute remediation.

See [security](docs/security.md), [performance measurements](docs/performance.md) and [LLMOps](docs/llmops.md).

## Known limitations

- The testbed has three services and intentionally engineered faults; its scores do not establish production generalization.
- Retrieval labels are provisional. Semantic citation entailment and prompt-injection resistance need broader human-reviewed tests.
- The short healthy benchmark exposure is not adequate for reliable false-alert-rate estimates.
- The compact CPU model and current verifier have measured quality limitations. A small local Qwen run produced structured-response errors, so real LLM quality is not claimed from that run.
- A locked Python audit currently reports a Pillow 13.0.0 advisory (GHSA-rr9w-vmjp-9cg9); the audit feed reported no fixed version at the time of the checked run. See the final verification report for this unresolved item.
- No external cloud deployment, cloud-provider LLM benchmark or public demo URL was performed as part of this review.

## Future work

Review retrieval relevance labels, expand fault families and service topologies, validate claim entailment against human annotations, investigate the verifier ablation regression, collect longer healthy windows, improve provider structured-output compatibility and rerun the vulnerability audit when an upstream Pillow fix is available.

## Documentation and contribution

- [Contributing](CONTRIBUTING.md)
- [API guide and generated OpenAPI](docs/api.md)
- [Model card](docs/model-card.md) and [dataset card](docs/dataset-card.md)
- [Architecture decisions](docs/adr/)
- [Three-minute demo script](docs/demo-script.md)
- [Interview preparation](docs/interview-prep.md)
- [Final verification report](docs/verification-report.md)
- [Windows deployment and CI guide](docs/deployment.md) and [GitHub Actions guide](docs/ci.md)

The project uses no required manual dataset download, Jupyter notebook or Google Colab workflow. Pretrained encoder and reranker weights are downloaded automatically on first initialization and cached locally.
