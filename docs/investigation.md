# Stateful incident investigations

Module 7 uses LangGraph 1.3.5 to implement a bounded, persistent investigation graph.
Its six nodes classify the incident, plan scoped evidence reads, collect evidence, rank
hypotheses, verify support and render a structured report. Conditional edges send the
workflow back to the planner when scoped trace evidence could resolve uncertainty.

## Setup

From the repository root, start Docker Desktop and use the existing local environment.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose --profile knowledge up --build --wait api worker knowledge-worker investigation-worker
Push-Location backend
& '.\.venv\Scripts\python.exe' -m app.knowledge_cli
Pop-Location
```

For Bash, use `test -f .env || cp .env.example .env` and run the seed command as
`(cd backend && uv run --locked python -m app.knowledge_cli)`. A fresh host environment
can be created using `uv sync --locked --project backend --group knowledge`.

The normal application API and investigation worker use the same configured provider.
Offline is the default deterministic software-test mode. To use the already downloaded
Qwen model locally, start Ollama with its cached model volume:

```powershell
docker run -d --name resolveai-ollama -p 127.0.0.1:11434:11434 -v resolveai-module6-ollama-models:/root/.ollama ollama/ollama:latest
docker exec resolveai-ollama ollama pull qwen2.5:0.5b
```

The model pull reuses cached weights when available. Set these values in the ignored
local .env for real LLM investigations:

```dotenv
RAG_PROVIDER=ollama
RAG_OLLAMA_URL=http://host.docker.internal:11434
RAG_OLLAMA_MODEL=qwen2.5:0.5b
RAG_PROVIDER_TIMEOUT=120
```

Recreate the API, detector worker and investigation worker with
`docker compose up -d --force-recreate api worker investigation-worker`.
For a host process use `http://127.0.0.1:11434` as the Ollama URL.
Qwen is a real small CPU model; the offline mode uses deterministic evidence rules and
is separately labelled. No Gemini key, external dataset, GPU or fine-tuning is required.

## Investigate a detected incident

The investigation worker uses its own Celery queue. Set
`INVESTIGATION_AUTO_TRIGGER=true` in .env and recreate the detector worker to
automatically queue one investigation per detected incident. Automatic dispatch selects
open and recently closed incidents, and retries pending submissions on later scoring passes.
Manual start works with the default automatic-dispatch setting disabled.

```powershell
docker compose --profile testbed run --rm scenario --fault timeout --requests 8 --phase-seconds 1 --seed 313 --ingest
docker compose exec -T worker python -m app.ml_tasks
$base = 'http://127.0.0.1:8000/api/v1'
$incidents = Invoke-RestMethod "$base/incidents"
$incidents | Select-Object id, affected_services, anomaly_count
$incidentId = $incidents[0].id
$job = Invoke-RestMethod -Method Post "$base/incidents/$incidentId/investigations"
$id = $job.id
Invoke-RestMethod "$base/investigations/$id"
Invoke-RestMethod "$base/investigations/$id/checkpoints"
curl.exe -N "$base/investigations/$id/events"
```

Allow the configured detector late-arrival interval before scoring if fresh telemetry is
still arriving. Use the configured API port. Supply the existing telemetry bearer token
as an Authorization header for protected endpoints. The incident and investigation IDs
are distinct. Repeated starts return the existing investigation. The event stream
replays persisted checkpoint summaries and sends heartbeats for up to 30 seconds;
reconnect using `Last-Event-ID` or `?after=<sequence>`. The investigation detail
returns the current typed state and final report when available.

```powershell
Invoke-RestMethod -Method Post "$base/investigations/$id/resume"
Invoke-RestMethod -Method Post "$base/investigations/$id/cancel"
```

Resume continues the persisted next node within the original deadline. A queued or
abandoned investigation can be cancelled immediately. An active investigation observes
the cancellation flag before selecting additional work and at bounded checkpoints. A
running read or provider request may take until its configured timeout to unwind.

## State, persistence and evidence policy

The Pydantic state includes incident ID, affected services, time range, authorized
dependency scope, hypotheses, collected evidence, tool history, iteration count,
diagnosis, verification status, plan cursor, budget usage and concise decision summary.
LangGraph routes on the next-node field. Each node writes an application-managed
PostgreSQL checkpoint, and each tool attempt is reserved durably before the read.
A session advisory lock serializes execution for an investigation. A worker failure
leaves the last committed state available for resumption; previously reserved work
is marked interrupted and continues within the existing call budget.

- Query logs, metrics, traces and service health only from the migrated inference
  database, inside the incident time window and authorized affected/dependency services.
  Service health reflects stored readiness observations. A trace must originate from
  a trace ID observed in the scoped logs.
- Service dependencies describe the configured gateway → order → payment chain.
  The worker has no fault-controller network, ground-truth mount, shell tool or
  general SQL tool. Queries use predefined SQLAlchemy statements in read-only
  transactions with a statement timeout.
- Runbooks and historical incident searches use the existing keyword retrieval
  interface under service/document-type filters. Historical incident retrieval
  selects ready revisions observed before the current incident. Retrieved text and
  application messages are untrusted evidence. Control routes and recognizable
  controller/label metadata are filtered, and allowed structured facts are projected.
- Explicit observations such as PostgreSQL connection errors or a downstream timeout
  carry more weight than latency symptoms. A diagnosis requires direct support and
  corroboration; conflicting or similarly strong competing evidence yields unknown.
  This is a rule-based ranking of observed signals, not a calibrated probability.
- In real LLM mode the analyzer presents the verified candidate IDs and a bounded
  evidence context. Structured selection is restricted to candidate IDs and actual
  evidence excerpts, then independently validated. Provider failures, unsupported
  claims or inadequate evidence produce an explicit unknown diagnosis. The structured
  report contains actual source references rather than private chain-of-thought.

Configuration in .env.example bounds graph iterations (3), tool attempts (24),
execution time (240 seconds), read timeouts (30 seconds), retries (1) and returned
rows (12). Each tool result is capped at 6,000 serialized bytes. Evidence and the
provider request are charged to a conservative UTF-8-byte token upper bound (24,000
by default), with a reserved provider budget and at most one real model selection.
Celery provides a hard execution ceiling as a final guard. No production-changing
actions are available.

## Real local LLM quality evaluation

The quality command replays a persisted incident against the same authorized
inference telemetry. It creates a fresh bounded graph state and reports the actual
provider outcome. Optional expected labels are evaluation inputs only; they are
compared after the graph completes and never supplied to the investigation.

```powershell
$env:RAG_PROVIDER='ollama'
$env:RAG_OLLAMA_URL='http://127.0.0.1:11434'
$env:RAG_OLLAMA_MODEL='qwen2.5:0.5b'
$env:RAG_PROVIDER_TIMEOUT='120'
$env:INVESTIGATION_TOKEN_BUDGET='30000'
Push-Location backend
& '.\.venv\Scripts\python.exe' -m app.investigation_quality --incident-id $incidentId --expected-service payment --expected-cause downstream_timeout
Pop-Location
```

The host database and Redis settings must point at the running application stack.
For Bash use the same variable assignments with `export` and run the command from
backend. Reports are written under ignored artifacts/investigation.

## Software tests and cleanup

```powershell
Push-Location backend
& '.\.venv\Scripts\python.exe' -m pytest -m "not integration and not smoke and not testbed and not telemetry and not ml_integration and not knowledge_integration and not rag_integration and not investigation_integration"
Pop-Location
docker compose --profile test run --build --rm -e RESOLVEAI_RUN_INVESTIGATION_INTEGRATION=1 -e RESOLVEAI_RUN_ML_INTEGRATION=1 -e RESOLVEAI_RUN_KNOWLEDGE_INTEGRATION=1 -e RESOLVEAI_RUN_RAG_INTEGRATION=1 smoke pytest -m "integration or smoke or ml_integration or knowledge_integration or rag_integration or investigation_integration"
docker compose --profile testbed run --build --rm -e RESOLVEAI_RUN_TESTBED=1 telemetry-check pytest -m "testbed or telemetry"
docker compose exec -T api alembic check
docker compose --profile knowledge --profile test --profile testbed --profile ml down
docker stop resolveai-ollama
```

The synthetic unit and database integration fixtures are explicitly identified.
They exercise healthy and missing signals, database errors, cascading timeouts,
contradictory observations, malicious evidence, model failure, retry/time/budget limits,
scope validation, interrupted checkpoints and cancellation. The real testbed and local
provider checks complement these deterministic tests.

## Git learning

A feature branch is a movable name for a separate line of commits. It isolates unfinished
work from main so changes can be reviewed and tested before integration. The working
directory and staging area are shared when you switch branches, so commit or otherwise
resolve pending changes before switching to an unrelated branch.

Optional workflow from the present branch:

```powershell
git branch --show-current
git switch -c feature/langgraph-investigation
# Stage the exact Module 7 files, review and commit.
git push -u origin feature/langgraph-investigation
git switch main
# Return to the feature branch whenever needed:
git switch feature/langgraph-investigation
```

The user performs every branch creation, switch, commit and remote push. If using the
normal current-branch workflow, stay on main and stage only the listed Module 7 files.
Review `git diff` and then `git diff --cached` before committing. Keep the local .env,
provider keys, downloaded weights, generated telemetry, training-only ground truth,
database volumes and quality reports outside Git.

## End-of-module report (2026-12-20)

### Implementation files

Created:

- backend/app/investigation_types.py, backend/app/investigation_models.py,
  backend/app/investigation_tools.py, backend/app/investigation_reasoning.py
- backend/app/investigation_graph.py, backend/app/investigation_store.py,
  backend/app/investigation_tasks.py, backend/app/investigation_api.py,
  backend/app/investigation_quality.py
- backend/migrations/versions/0007_investigations.py
- tests/test_investigation.py, tests/test_investigation_integration.py, docs/investigation.md

Modified:

- .env.example, README.md, compose.yaml, docs/architecture.md, docs/roadmap.md
- backend/app/main.py, backend/app/ml_tasks.py, backend/app/worker.py,
  backend/app/settings.py, backend/app/rag_answer.py, backend/app/rag_retrieval.py
- backend/migrations/env.py, backend/pyproject.toml, backend/uv.lock

Interview concepts include conditional graph routing, checkpoint recovery, idempotent
dispatch, concurrency locks, bounded tool orchestration, evidence provenance, distinguishing
propagated symptoms from direct dependency failures, and conservative abstention. The
application owns its JSONB checkpoint store and resumes LangGraph from the saved next node.
The lockfile pins the graph runtime and dependencies. Existing retrieval contracts and the
normal anomaly scoring result format remain compatible.

### Observed testbed and quality results

The isolated development testbed executed real application requests and exported the
observed telemetry. The existing trained detector automatically triggered an investigation
on each new incident. No scenario metadata or ground-truth labels were supplied to the
investigation. The initial development timeout run yielded a conservative unknown result
because propagated latency and a direct timeout ranked equally. The ranking was revised to
give specific dependency error evidence greater weight, then exercised on new episodes.

| Development episode | Requests | Ingested records | Detector anomalies | Investigation result |
| --- | ---: | ---: | ---: | --- |
| Initial payment timeout | 24 | 340 | 35 | Unknown; competing hypotheses |
| Repeated payment timeout | 24 | 340 | 32 | Supported payment downstream timeout, 22 tool attempts |
| Order database failure | 24 | 306 | 6 | Supported order database connection failure, 20 tool attempts |
| Healthy workload | 24 | 348 | 8 | Unknown; insufficient root-cause evidence, 24 tool attempts |

The healthy workload demonstrates that a detector false alert need not become a fabricated
root cause. All four telemetry imports reported zero rejected records. The live event API
replayed 54 ordered checkpoint events for the supported timeout investigation; cursor
reconnection and repeated start returned the same investigation. An explicit cancellation
fixture was queued while the worker was stopped and cancelled before any evidence reads.
Docker inspection confirmed the investigation worker has no mounted volumes and uses only
the application network, outside the private fault-controller network.

Real-provider quality checks used the cached Ollama qwen2.5:0.5b CPU model (model ID
a8b0c5157701). The first preliminary run timed out on a verbose structured response and
returned unknown. The selection schema was then bounded to one short exact excerpt,
one concise limitation and 300 generated tokens. The reusable quality command completed
two real Ollama evaluations:

| Episode | Actual verified diagnosis | Expected cause/service match |
| --- | --- | --- |
| Repeated payment timeout | downstream_timeout / payment | Yes |
| Order database failure | database_connection / order | Yes |

Both used the real model, selected a grounded candidate and passed the independent
verification step. The results are saved locally in artifacts/investigation/ollama_timeout.json
and artifacts/investigation/ollama_database.json. This is a two-episode quality smoke test,
with the expected labels compared after the graph. It establishes neither calibrated
confidence nor general diagnosis accuracy. Gemini was not needed or configured.

The host software suite collected 87 tests and passed 81 with six Compose-only tests
deselected. This includes the 11 new unit tests and two database integration tests.
The final Linux Docker suite passed 10 integration/smoke tests and three testbed/telemetry
tests, overlapping seven of the host integration tests. All 87 unique cases therefore
passed. Alembic upgraded successfully and reported no new schema operations. The
114-package locked dependency resolution was verified. Completed and cancelled jobs
remained readable after the API and investigation worker were rebuilt and restarted.
