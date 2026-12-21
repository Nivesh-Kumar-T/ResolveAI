# Module 10 – ResolveAI dashboard

The Next.js App Router dashboard uses typed TypeScript contracts, the existing shadcn-style card and button components, Tailwind CSS, Recharts and React Flow. The layout has responsive navigation, light and dark themes, loading, error and empty states. No operational analytics or generated answers are fabricated in the UI.

## Local setup

Docker Desktop should be running in Linux container mode. For the complete local demonstration, configure separate reviewer and demo credentials in one PowerShell session:

```powershell
function New-LocalToken {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    -join ($bytes | ForEach-Object { $_.ToString('x2') })
}
$reviewToken = New-LocalToken
$demoToken = New-LocalToken
$env:REVIEWER_TOKENS = (@{operator=$reviewToken} | ConvertTo-Json -Compress)
$env:DEMO_TOKEN = $demoToken
$env:DEMO_ENABLED = 'true'
$env:APP_ENV = 'development'
$env:DASHBOARD_READ_ONLY = 'false'

docker compose --profile testbed --profile demo --profile ml --profile knowledge up --build --wait api frontend worker beat investigation-worker knowledge-worker demo-controller
```

Bash equivalent for token creation is `review_token=$(openssl rand -hex 32)`, `demo_token=$(openssl rand -hex 32)`, `export REVIEWER_TOKENS=$(printf '{"operator":"%s"}' "$review_token")`, `export DEMO_TOKEN="$demo_token" DEMO_ENABLED=true APP_ENV=development DASHBOARD_READ_ONLY=false`. The Compose command is the same.

Open http://localhost:3000. Enter the reviewer and demo tokens in **Credentials** (retrieve their values privately from the same shell if needed). Enter a separate telemetry credential if your existing API is configured with one. The browser retains credentials in memory until a full page reload; credentials are never stored in browser history, localStorage or sessionStorage. The theme preference and this tab's chat history are stored locally and chat history can be cleared.

The configured Ollama or cloud provider remains available through the existing RAG settings. Offline mode is explicitly labeled deterministic test output. The dashboard needs no new external LLM API key. The existing trained anomaly artifact is needed for detection; the [ML guide](ml.md) describes automatic training if it is missing. Celery Beat schedules scoring, and fresh records may remain unscored until the configured late-arrival interval passes.

For a fresh knowledge database, index the bundled sources from the repository root after the API and knowledge worker are ready.

```powershell
Push-Location backend
uv run --locked python -m app.knowledge_cli --api http://127.0.0.1:8000
Pop-Location
```

With the existing backend virtual environment, set `$env:PYTHONPATH='backend;.'` and run `backend/.venv/Scripts/python.exe -m app.knowledge_cli --api http://127.0.0.1:8000`. Wait for documents to become ready on the Knowledge base page.

To use the downloaded local Qwen model, start Ollama using the [retrieval guide](retrieval.md) and set these variables before starting Compose.

```powershell
$env:RAG_PROVIDER = 'ollama'
$env:RAG_OLLAMA_URL = 'http://host.docker.internal:11434'
$env:RAG_OLLAMA_MODEL = 'qwen2.5:0.5b'
```

For frontend-only development with Node 24:

```powershell
Set-Location frontend
npm ci
npm run dev
```

The local frontend defaults to http://127.0.0.1:8000 as the upstream API. Use a server-side API_BASE_URL override if necessary. Docker is the supported local demo path because the controller is private to its Compose networks.

## Pages and API contracts

| Page | Features | Live API |
| --- | --- | --- |
| / Overview | Service health, observed server requests, error rate, latency charts, active incident count, recent severity distribution | GET /api/v1/dashboard/overview and /health/ready |
| /monitoring Live monitoring | Server-side log substring search, severity/service/time filters, paginated logs, metric series and anomaly markers, trace spans | GET /api/v1/telemetry/logs, metrics, traces and /api/v1/anomalies |
| /incidents Incident investigation | Incident selector, live investigation checkpoints, ranked hypotheses, evidence viewer, review controls, report export, audit and historical indexing | Existing incident, investigation, report, reviews, audit, history-index and SSE endpoints |
| /topology Service topology | Interactive observed graph, dependency latency/error edges, service health and probable root cause | GET /api/v1/dashboard/topology or /api/v1/incidents/{id}/topology |
| /knowledge Knowledge base | Upload, indexing progress, version update, preview of latest ready chunks, keyword search and confirmed deletion | Existing document APIs, GET /api/v1/documents/{id}/chunks and POST /api/v1/rag/retrieve |
| /assistant AI assistant | Streaming verified RAG answers, per-tab chat history, retrieval controls, clickable citations, excerpts and abstentions | POST /api/v1/rag/chat/stream and GET /api/v1/rag/chunks/{id} |
| /evaluation Model evaluation | Actual saved held-out anomaly metrics, retrieval ranking and resource comparisons, topology/agent accuracy and ablations | GET /api/evaluation, a server-only frontend endpoint that returns aggregate metrics from allowlisted local reports |
| /demo Local demo control | Start a healthy workload, trigger a supported expiring fault episode, import real telemetry, recover services | Private demo controller GET /status and POST /run, /recover |
| /system | API, PostgreSQL and Redis readiness | GET /health/ready |

The overview counts unique observed SERVER spans across all services, not just gateway checkouts. Latencies and error rates are aggregated from actual trace data. Health is based on the latest stored service health gauge and is unknown after two minutes without an observation. Severity distribution uses the same heuristic as the investigation report on up to 500 incidents in the selected range. The live metric and anomaly views display up to the latest 250 samples each. The service topology without an incident is scoped to the configured three testbed services.

The Next.js backend-for-frontend forwards only explicitly allowed routes to the configured API and passes the operator's bearer credential without adding a server-side privileged token. It streams SSE bodies directly. Reviewer credentials are distinct, and the backend still validates review version, authorization and evidence scope.

The model evaluation endpoint reads bounded files from the frontend's read-only evaluation mounts. It returns aggregated metrics only, excluding per-episode predictions, questions, evidence and held-out labels. It does not mount the ground-truth directory into the API or agents. Missing reports, latency and monetary cost measurements display an unavailable or not-recorded state. CPU time and peak memory are shown when present in the original benchmark. Re-run the existing ML, retrieval and topology evaluation commands to refresh the saved results.

## Demo isolation and public read-only mode

The demo controller runs only in the optional demo profile. It requires DEMO_ENABLED=true, a local demo credential, a development or test APP_ENV, and DASHBOARD_READ_ONLY=false. The frontend applies the same restrictions to both the page and proxy routes. Set DASHBOARD_READ_ONLY=true for a public read-only workspace; the frontend rejects document and incident mutations, and demo routes are disabled. The controller itself checks this setting as well as APP_ENV.

Only the dedicated controller is connected to the private testbed network and a separate frontend/control network. It has no Docker socket or host command execution route. It invokes the existing allowlisted scenario and recovery functions, uses the shared workload lock to prevent concurrent scenario runners, bounds traffic counts and delays, and checks service recovery. Demo telemetry carries the data_origin=local_demo attribute. Fault labels, seeds and controller timelines are not included in the ingestion payload. The agent workers have no demo-control connection or tool.

## Testing

```powershell
Set-Location frontend
npm ci
npm run typecheck
npm run build
npx playwright install chromium

$env:PLAYWRIGHT_BASE_URL = 'http://127.0.0.1:3000'
$env:PLAYWRIGHT_REVIEWER_TOKEN = $reviewToken
$env:PLAYWRIGHT_DEMO_TOKEN = $demoToken
npm run test:e2e
```

The live Playwright test uses an authorized isolated demo stack and actual API responses. It covers a real timeout, detector incident, streamed investigation, evidence, reviewer decisions, report downloads, historical indexing, topology, trace inspection, document upload/update/delete and RAG chat. A labeled fixture document is used for the document and chat operations. Tests exercise desktop and mobile Chromium viewports and theme switching; screenshots are generated in frontend/test-results. Do not run mutation tests on a shared or production environment.

To test public read-only behavior, recreate the isolated frontend with DASHBOARD_READ_ONLY=true, then set PLAYWRIGHT_READ_ONLY=1 and use `node node_modules/@playwright/test/cli.js test --grep 'public.*read-only'` from the frontend directory. For production mode, recreate the frontend with APP_ENV=production, set PLAYWRIGHT_PRODUCTION_DEMO_GUARD=1 and run `node node_modules/@playwright/test/cli.js test --grep 'production.*disables'`. The remaining layout tests can also run without reviewer or demo credentials. The mutation workflow is skipped unless both authorized test tokens are supplied.

For backend endpoint tests, start a migrated PostgreSQL/Redis environment, set RESOLVEAI_RUN_INVESTIGATION_INTEGRATION=1 and run `uv run --locked --project backend pytest -c backend/pyproject.toml tests/test_dashboard.py` from the repository root.

Stop the local stack with `docker compose --profile testbed --profile demo --profile ml --profile knowledge down`. Keep the named database volumes for ordinary development.

### Observed verification

- Windows Node 24 TypeScript validation and production build passed. The final Linux Docker frontend build also passed.
- The host backend suite passed 95 tests with six Compose-only tests skipped. Docker smoke and database connectivity passed four tests (one overlaps the host suite), testbed passed two and telemetry ingestion passed one. All 101 backend tests passed across these runs.
- Playwright passed the full authorized desktop workflow and two desktop/mobile layout tests. Separate production and public read-only runs passed their dedicated guards. The final responsive rerun passed both layouts. Duplicate mobile mutation and security cases were intentionally skipped.
- Real timeout traffic produced 72 observed SERVER spans, an incident with 26 anomalies, and an evidence-backed investigation. The saved evaluation endpoint loaded three ML methods, four retrieval strategies and three topology reports. Its retrieval relevance labels are provisional and unavailable cost measurements remain unrecorded.
- Automated browser tests used the deterministic offline provider, explicitly labeled in the chat interface. A fixture document was used for upload/update/search/deletion. An additional browser check selected a real runbook citation, loaded the source chunk, reloaded chat history and cleared it. Screenshots are local ignored output in `frontend/test-results` and `reports/generated/module10`.
- A separate real browser chat used the cached Ollama `qwen2.5:0.5b` CPU model. It streamed an insufficient-evidence answer because a citation or evidence excerpt failed verification; the frontend displayed the provider and limitation. This validates integration and the verification fallback, while answer quality remains dependent on the selected model.

## Frontend engineering and Git

package.json declares direct dependency versions and scripts. package-lock.json records the complete resolved dependency graph, including transitive versions and integrity hashes. npm ci installs that graph consistently in a fresh checkout and in Docker. Commit both package files together. node_modules, .next, generated TypeScript caches, browser binaries, test-results and Playwright reports are reproducible local output and are ignored. Keep credentials, generated datasets, model files and raw benchmark artifacts outside Git.

## Reviewing changes on GitHub

After pushing, open the repository on GitHub, select the main branch and open the commit history. Select the new commit to inspect each changed file. Added lines are green and removed lines are red. Expand surrounding context to inspect the changes. For multiple commits, open the repository's compare page, select the older commit as the base and the newer commit as the comparison. For pull requests, use the Files changed tab. See [GitHub's compare guide](https://docs.github.com/en/pull-requests/how-tos/commit-changes/comparing-commits).
