# ResolveAI interview preparation

## 60-second project summary

ResolveAI is an evidence-grounded incident detection and investigation platform. I built a local microservice testbed that emits correlated OpenTelemetry spans, structured logs and metrics, then ingests them into PostgreSQL. A CPU detector, hybrid knowledge retrieval and a bounded LangGraph workflow help rank possible causes. Operators inspect citations and review proposals in a Next.js dashboard. The project keeps fault labels outside inference and reports measured quality limitations rather than treating a correlation or model score as proof.

## Architecture questions to prepare for

### Why store logs, metrics and traces as separate tables?

They have different fields, query shapes, identities and indexes. A single generic table would weaken validation and make common time/service/correlation queries less direct.

### How do you avoid evaluation leakage?

Episode seed groups are split chronologically. Training labels and controller metadata live separately from inference records and are not mounted in agent or API services. Benchmark evaluators join labels only after predictions are recorded.

### Why use Isolation Forest and simple baselines?

Isolation Forest is a CPU-friendly unsupervised baseline fitted on healthy training windows. Static and rolling MAD detectors are transparent comparators. On the saved test set, rolling MAD beat Isolation Forest F1 (0.914 vs 0.697), illustrating why model complexity is not evidence of better behavior.

### Why combine keyword and vector retrieval?

Keyword matching is strong for exact service names, errors and identifiers; dense similarity can retrieve semantically related passages. Reciprocal-rank fusion combines their orderings, and a CPU cross-encoder reranks candidates. In the measured benchmark, reranking raised nDCG but p95 latency reached 679.7 ms, so retrieval quality has a performance cost.

### How does the agent stay bounded?

LangGraph nodes are typed, checkpointed and iteration-limited. Tool calls have validated arguments, timeouts and output limits. Tools are scoped read-only telemetry, topology and knowledge operations; the graph has no shell or arbitrary SQL capability. It returns unknown if support is insufficient.

### What does topology add?

Observed parent-child spans form a directed graph. Temporal ordering, error concentration, trace failures and documentation relevance contribute to a deterministic candidate score. The score expresses ranking evidence, not a causal probability. In the saved benchmark, the topology agent did not outperform the agent without the verifier ablation on the reported localization metrics.

### Why require human review?

Evidence can be incomplete, contradictory or misleading. Review actions have an expected version and immutable audit entry. Approval records a decision but does not execute infrastructure changes.

## Honest limitations to mention

- The benchmark has three services and controlled synthetic faults.
- Retrieval relevance labels are provisional and generated from headings.
- Citation scoring uses deterministic support proxies, not human semantic entailment.
- Short healthy exposure makes false-alert-per-hour estimates unstable.
- A small local Qwen model failed structured answer validation in the recorded run.
- The Python security audit reports an unresolved Pillow advisory with no fix version listed by the audit feed.

## Resume bullets (verified scope only)

- Built a Dockerized FastAPI and Next.js incident observability platform with PostgreSQL/pgvector, Redis/Celery and OpenTelemetry instrumentation.
- Implemented an automated local testbed producing labeled logs, metrics and distributed traces; a final quick run generated 15 episodes and ingested 4,986 telemetry records with zero rejects.
- Implemented CPU anomaly baselines and Isolation Forest training, grouped chronological evaluation, hybrid RAG, bounded LangGraph investigations and evidence-linked review workflows.
- Ran a saved 108-episode benchmark and documented measured ML, retrieval, diagnosis and ablation results with sample sizes and limitations.
- Added a Docker bootstrap, automated tests, responsive dashboard checks, versioned model and dataset documentation, and GitHub Actions CI.

Use these only when they match the code and results you can explain. Do not claim cloud deployment, production incident improvement or general-purpose security certification.
