# ResolveAI

ResolveAI is a 2027 AIML portfolio project for investigating incidents in a distributed software system. The planned platform detects anomalous service behavior, traces it across dependencies, retrieves relevant runbooks and past incidents, and presents a diagnosis with evidence an operator can inspect. An operator reviews any proposed remediation.

## Project status

Module 0 defines the architecture, delivery plan and Git workflow. The repository currently contains documentation and ignore rules. Application setup and executable demonstrations begin in the next module.

## Planned workflow

1. Generate healthy and faulty workloads in an isolated microservice testbed.
2. Collect logs, metrics and traces and build versioned features for CPU-based anomaly detection.
3. Retrieve technical documents and historical incidents using keyword and vector search followed by a cross-encoder reranker.
4. Use LangGraph to investigate service dependencies, rank possible causes, verify supporting evidence and produce citations.
5. Review evidence and remediation proposals in a web dashboard. Measure detection, retrieval and investigation quality with repeatable evaluations.

## Planned stack

| Area | Technologies |
| --- | --- |
| API, persistence and jobs | Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL, pgvector, Redis, Celery |
| Investigation and ML | scikit-learn, Sentence Transformers, NetworkX, LangGraph, configurable cloud and local LLMs, deterministic offline testing |
| Dashboard | Next.js, TypeScript, Tailwind CSS, shadcn/ui |
| Observability and delivery | OpenTelemetry, Prometheus, Langfuse, Pytest, Playwright, Docker Compose, GitHub Actions |

## Start here

- [Git and GitHub setup](docs/git-guide.md)
- [Architecture, database design and API contracts](docs/architecture.md)
- [Module roadmap and acceptance criteria](docs/roadmap.md)
- [Project rules for coding assistants and contributors](AGENTS.md)
