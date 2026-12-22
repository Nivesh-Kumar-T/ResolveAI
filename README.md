# ResolveAI

ResolveAI is a 2027 AIML portfolio project for investigating incidents in a distributed software system. The planned platform detects anomalous service behavior, traces it across dependencies, retrieves relevant runbooks and past incidents, and presents a diagnosis with evidence an operator can inspect. An operator reviews any proposed remediation.

## Project status

The dashboard reads live API readiness, including PostgreSQL with pgvector and Redis. The private testbed generates labelled telemetry, and ingestion stores logs, metrics and spans in PostgreSQL. Module 4 trains, evaluates and serves a CPU anomaly detector and groups anomalous windows into incidents. Modules 5 and 6 add versioned knowledge indexing, four retrieval strategies and evidence-verified chat. Module 7 adds checkpointed LangGraph incident investigations. Module 8 adds observed service topology and evidence-weighted root cause localization. Module 9 adds incident lifecycle management, reviewer authentication, audit history, report export and reviewed historical indexing. Module 10 delivers the operational dashboard with monitoring, investigations, topology, knowledge, assistant chat, evaluation and local demo controls.

Module 11 adds the comprehensive AI benchmark, automated generation of 108 testbed episodes, held-out comparisons, evaluation stress fixtures, ablations and model evaluation dashboard reports.

Module 12 adds account and role security, reliability controls, performance optimization and opt-in LLM observability. Module 13 adds automated Docker initialization, production and public read-only deployment configurations, and GitHub Actions quality checks.

## Start locally

Run these commands from the repository root with Docker running in Linux container mode and Docker Compose v2 or later available. Windows can use Docker Desktop.

With Python 3.12 or later installed, initialize the complete local workspace with one command:

```powershell
python scripts/bootstrap.py
```

Bootstrap creates missing configuration securely, applies migrations, reuses or trains an anomaly model, initializes the knowledge base and cached pretrained models, and starts healthy services. Use `python scripts/bootstrap.py --full` for the additional isolated testbed and observability stack. See the [deployment guide](docs/deployment.md) for local credentials, restart, backup and production instructions.

For the earlier infrastructure-only workflow, use the PowerShell development script:

```powershell
.\scripts\dev.ps1
```

The PowerShell script copies `.env.example` to `.env` if needed, builds the images, runs migrations and waits for the services. Both PowerShell and Bash can issue the Compose commands directly.

```powershell
Copy-Item .env.example .env    # Run once, if .env does not yet exist
docker compose up --build --wait
```

In Bash, use `test -f .env || cp .env.example .env` for the first step.

If a host port is already in use, change the relevant port in `.env` and rerun the command. For example, `POSTGRES_PORT=15432` publishes the database on port 15432 while containers continue to connect to port 5432 internally.

- Dashboard at [http://localhost:3000](http://localhost:3000).
- OpenAPI at [http://localhost:8000/docs](http://localhost:8000/docs).
- `/health/live` checks that the API process responds. `/health/ready` checks PostgreSQL, including the vector type, and Redis. It returns HTTP 503 with per-component status when a dependency is unavailable.
- `/api/v1/status` confirms the versioned API is mounted.

```powershell
docker compose ps -a
Invoke-RestMethod http://localhost:8000/health/ready
docker compose --profile test run --build --rm smoke
```

The migration container should show exit code `0`, and readiness should report `ready` with both components `up`. The smoke suite checks the real migration and vector operator, API endpoints, and health rendering on both dashboard pages. The Compose worker health check verifies Celery can respond over Redis. `docker compose --profile test --profile testbed down` stops the stack while keeping the database volume. On Windows, use `.\scripts\dev.ps1 -Mode Test` or `.\scripts\dev.ps1 -Mode Down` as equivalents.

## Generate testbed data

```powershell
docker compose --profile testbed run --build --rm scenario --mode quick
docker compose --profile testbed run --rm scenario --mode benchmark --seed 42 --seed 73
```

Each command starts or checks the testbed services, runs seeded traffic through the three services, verifies the expected fault outcomes and publishes datasets under `data/generated/`. Inference files and training labels have separate manifests and directories. The [testbed guide](docs/testbed.md) covers individual scenarios, signal formats, testing, recovery and cleanup.

To store a scenario's inference telemetry in PostgreSQL and query it, use the [telemetry ingestion guide](docs/telemetry.md).

## Train and evaluate on CPU

```powershell
uv run --locked --project backend python -m ml.pipeline --mode quick
```

The pipeline automatically prepares real testbed data when needed. See the [ML guide](docs/ml.md) for full mode, reports, and scheduled inference.

## Knowledge base

Start the dedicated indexing worker with `docker compose --profile knowledge up --build --wait api worker knowledge-worker`. See the [knowledge guide](docs/knowledge.md) for ingestion, source licensing, seeding, configuration and verification.

## Retrieval and knowledge chat

Start the API and knowledge worker, seed the corpus, then open the dashboard's Knowledge chat page. Use the [retrieval guide](docs/retrieval.md) for strategy selection, provider settings, citation verification, streaming and the benchmark.

## Agentic incident investigations

The investigation worker runs bounded LangGraph workflows against incident-scoped telemetry
and runbooks. Start an investigation from a detected incident or enable automatic dispatch.
See the [investigation guide](docs/investigation.md) for local Ollama, checkpoint replay,
streaming events, cancellation and verification.

## Develop on the host

For faster API and frontend edits, install Python 3.12 or 3.13, uv 0.13.12, and Node.js 24 with npm. Use the same root `.env` template and leave the application ports free before starting host processes.

```powershell
docker compose up -d --wait db redis
Push-Location backend
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked pytest -m "not integration and not smoke and not testbed and not telemetry and not ml_integration and not knowledge_integration and not rag_integration and not investigation_integration"
uv run --locked uvicorn app.main:create_app --factory --host 127.0.0.1 --reload --no-access-log
```

In another shell from the repository root, start the frontend.

```powershell
Set-Location frontend
npm ci
npm run dev
```

The frontend defaults to `http://127.0.0.1:8000` and accepts a server-only `API_BASE_URL` override. Run `npm run typecheck` and `npm run build` from `frontend` to validate the production build. Containerize Celery on Windows. For port overrides and a host-side integration test command, see the [infrastructure guide](infra/README.md).

## Topology-aware root cause analysis

See the [topology guide](docs/topology.md) for the graph API, scoring configuration, held-out evaluation and measured comparisons.

## Incident management and human review

See the [incident review guide](docs/incident-review.md) for reviewer credentials, lifecycle transitions, report exports and historical knowledge publication.

## Complete frontend dashboard

See the [dashboard guide](docs/dashboard.md) for local demo configuration, review credentials, page/API contracts, saved evaluation results and Playwright testing.

## Comprehensive AI benchmark

From the repository root, start a migrated local PostgreSQL instance and install the locked CPU knowledge and ML dependencies as described in the [evaluation guide](docs/evaluation.md). Then run:

```powershell
$env:PYTHONPATH='backend;.'
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode quick --suite all
```

The CLI generates testbed data when no dataset is selected, indexes missing frozen canonical sources, and writes measured JSON, CSV, plots and reports. For 108 episodes, use `--mode full`. See the guide for local Ollama, explicit cloud budgets, individual suites and held-out evaluation.

## Repository layout

| Directory | Purpose |
| --- | --- |
| `backend/` | API, settings, persistence, migrations, and worker configuration |
| `frontend/` | Next.js dashboard and UI components |
| `services/` | Private gateway, order and payment services, telemetry and dataset collection |
| `ml/`, `evaluation/`, `data/` | ML and evaluation entry points and local dataset outputs |
| `infra/`, `scripts/` | Infrastructure reference and repeatable development commands |
| `docs/`, `tests/` | Architecture and learning guides, plus unit, integration, and smoke tests |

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

- [One-command deployment, VM, HTTPS and backup guide](docs/deployment.md)
- [GitHub Actions and beginner CI workflow guide](docs/ci.md)
- [Security, account provisioning and reliability](docs/security.md)
- [Performance measurements and bounded load checks](docs/performance.md)
- [Opt-in Langfuse observability](docs/llmops.md)
- [Git and GitHub setup](docs/git-guide.md)
- [Architecture, database design and API contracts](docs/architecture.md)
- [Module roadmap and acceptance criteria](docs/roadmap.md)
- [Project rules for coding assistants and contributors](AGENTS.md)
