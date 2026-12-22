# ResolveAI delivery roadmap

Each module builds on the previous ones. Acceptance criteria describe intended checks. Record actual commands, results and unresolved issues in the [final verification report](verification-report.md).

| Module | Scope and handoff | Acceptance criteria |
| --- | --- | --- |
| 0. Foundation | Project instructions, architecture, initial README and Git hygiene. | A clean repository has documented setup, ignore rules and a user-run Git workflow. |
| 1. Scaffolding | FastAPI application factory, settings, persistence, frontend base and development infrastructure. | App and health checks start from documented local commands. |
| 2. Testbed | Gateway/order/payment services, real downstream calls, telemetry and controlled faults. | Seeded traffic and recovery work through service boundaries; labels stay private. |
| 3. Ingestion | Validated, idempotent log, metric and trace ingestion with query APIs. | Real testbed records reach storage, retries deduplicate and invalid payloads are bounded. |
| 4. Detection | Automated data, feature extraction, CPU training, evaluation and inference. | Chronological episode splits, versioned artifacts, baseline metrics and explicit missing-artifact status. |
| 5. Knowledge base | Provenance-aware files, versioned chunks, embeddings and background indexing. | Replays deduplicate, deletion works and sources retain license/location metadata. |
| 6. RAG | Dense, keyword, hybrid and cross-encoder retrieval with verified citations. | Retrieval uses real chunks, bounds context, abstains on insufficient evidence and reports measured benchmarks. |
| 7. Investigations | Persistent LangGraph state, typed read-only tools, verification and report generation. | Tool/iteration limits, checkpointing, safe unknown outcomes and untrusted-input tests. |
| 8. Topology | NetworkX dependencies and deterministic root-cause candidate scoring. | Candidates expose support, contradictions, uncertainty and held-out comparison results. |
| 9. Incident review | Lifecycle transitions, reviewer actions, audit events and exports. | Authorization and transitions are tested; approval never executes external changes. |
| 10. Dashboard | Responsive monitoring, incidents, topology, knowledge, assistant and evaluation UI. | Typed API wiring, loading/error/empty states, SSE and desktop/mobile Playwright coverage. |
| 11. Evaluation | Versioned multi-system benchmark, held-out splits, ablations and reports. | Data and labels are isolated; metrics, plots and limitations are tied to recorded runs. |
| 12. Security/reliability | Authentication, rate limits, redaction, LLMOps and bounded failure handling. | Security regression checks and measured operational results are documented. |
| 13. Deployment/CI | Bootstrap, Compose profiles, production/public overlays and GitHub Actions. | Local deployment and deterministic CI checks are reproducible; external deployment stays operator-controlled. |
| 14. Portfolio review | Final audit, screenshots, portfolio docs and verification report. | README reflects actual measured results, docs links resolve, tests and unresolved issues are reported. |

## Reproducibility

Modules 1–10 are documented in the component guides linked from the README. Modules 11–14 add the comprehensive [evaluation suite](evaluation.md), [security and reliability](security.md), [deployment and bootstrap](deployment.md), [CI workflows](ci.md), and final portfolio materials described below.

Keep a small set of synthetic test fixtures in source control and write generated data, trained models and evaluation outputs under the ignored directories described in [the architecture](architecture.md) and [.gitignore](../.gitignore). Keep metric results tied to an evaluation manifest. Choose quality thresholds on validation data and freeze them before held-out scoring.

Module 11 delivers the [comprehensive AI evaluation suite](evaluation.md), including 108-episode generation, chronological splits, six diagnosis strategies, four ablations, replay stress fixtures, CPU benchmarking and dashboard aggregate reports.

Module 12 delivers [security and reliability](security.md), [LLM observability](llmops.md) and [performance measurements](performance.md). Module 13 delivers [deployment and bootstrap automation](deployment.md) plus [CI and manual bounded evaluation workflows](ci.md). Module 14 prepares the [portfolio README](../README.md), [contribution guidance](../CONTRIBUTING.md), [model and dataset cards](model-card.md), [API reference](api.md), [architecture decision records](adr/README.md), [demo script](demo-script.md), [interview notes](interview-prep.md) and [final verification report](verification-report.md). External hosted deployment and workflow execution remain owner-operated.

The final review ran CPU training on 15 fresh local episodes and exercised model verification and database-backed inference after ingestion. It also recorded the previously measured 108-episode evaluation separately. See [final verification](verification-report.md) for exact results and the unresolved dependency audit.

## Interview topics by milestone

| Modules | Concepts |
| --- | --- |
| 0-3 | Git snapshots and upstream tracking, service boundaries, distributed trace propagation, telemetry schemas, idempotency and migrations |
| 4-6 | Episode-level leakage prevention, anomaly baselines, threshold selection, dense and keyword retrieval, reranking cost |
| 7-9 | Checkpoints, graph direction, evidence provenance, causal uncertainty, human authorization and auditability |
| 10-11 | Typed UI/API contracts, responsive testing, held-out evaluation, ablations and benchmark bias |
| 12-14 | Secret boundaries, reliability, reproducible delivery, contribution practice and honest portfolio evidence |
