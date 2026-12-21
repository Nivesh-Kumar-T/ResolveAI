# Module 9 – Incident lifecycle and human review

ResolveAI separates the detector's inactivity timestamp from the operator's lifecycle. The original `closed_at` field continues to mean that the anomaly grouping became inactive; use `lifecycle_state` for human incident management.

## Lifecycle

| State | Meaning | Allowed next states |
| --- | --- | --- |
| DETECTED | The detector emitted an incident | INVESTIGATING, ACKNOWLEDGED |
| INVESTIGATING | An investigation is queued or running | REVIEW_REQUIRED |
| REVIEW_REQUIRED | Investigation completed or was cancelled and awaits human review | ACKNOWLEDGED, INVESTIGATING |
| ACKNOWLEDGED | An operator accepted responsibility | INVESTIGATING, RESOLVED |
| RESOLVED | An operator recorded resolution | CLOSED |
| CLOSED | Terminal human closure | None |

An operator can acknowledge a detection before investigation when needed. An investigation automatically enters INVESTIGATING and moves to REVIEW_REQUIRED on terminal completion or cancellation. Approving, rejecting and correcting a diagnosis record feedback without advancing the lifecycle. Requesting more evidence sends a terminal investigation through a fresh bounded collection round using the same investigation ID, preserving previous checkpoints and prioritizing previously unread traces.

The migration initializes existing incidents based on any existing investigation. It leaves old detector timestamps intact. An incident marked resolved or closed cannot receive new anomaly windows; the detector can create a subsequent incident.

## Reviewer authorization

The normal telemetry credential continues to authorize the existing telemetry and investigation endpoints. Review, audit and report-export endpoints require a **separate named reviewer bearer credential**, even in development. Reviewer identity comes from the authenticated token, and requests cannot supply their own actor. Empty reviewer configuration disables reviewer access. Use a distinct high-entropy token of at least 32 ASCII characters for each reviewer. Tokens are never passed to the agent.

Create a local secret in a PowerShell session. This sets environment variables for the Compose command without writing credentials to Git or printing the token.

```powershell
$reviewBytes = New-Object byte[] 32
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($reviewBytes)
$rng.Dispose()
$reviewToken = -join ($reviewBytes | ForEach-Object { $_.ToString('x2') })
$env:REVIEWER_TOKENS = (@{operator=$reviewToken} | ConvertTo-Json -Compress)
$reviewHeaders = @{Authorization="Bearer $reviewToken"}
docker compose --profile knowledge up --build --wait api worker investigation-worker knowledge-worker
```

For Bash:

```bash
review_token=$(openssl rand -hex 32)
export REVIEWER_TOKENS=$(printf '{"operator":"%s"}' "$review_token")
docker compose --profile knowledge up --build --wait api worker investigation-worker knowledge-worker
```

If you want persistent local credentials, configure the reviewer-token JSON mapping in your ignored .env or a secret manager. Configure independent credentials per reviewer, and rotate them by updating the mapping and recreating the API. A cloud LLM key is unnecessary. The previously configured Ollama model remains supported.

## Create and review an incident

Generate and ingest an operational testbed episode and run the detector as described in the [investigation guide](investigation.md). For an existing incident, use its identifier. If telemetry authorization is configured, supply its bearer credential separately for the original incident and investigation endpoints.

```powershell
docker compose --profile testbed run --rm scenario --fault timeout --requests 8 --phase-seconds 1 --seed 349 --ingest
# Wait for the configured ML_LATE_ARRIVAL_SECONDS before scoring.
docker compose exec -T worker python -m app.ml_tasks

$base = 'http://127.0.0.1:8000/api/v1'
$incidentId = (Invoke-RestMethod "$base/incidents")[0].id
$path = "$base/incidents/$incidentId"
Invoke-RestMethod -Method Post "$path/investigations"
$report = Invoke-RestMethod "$path/report" -Headers $reviewHeaders
$report | ConvertTo-Json -Depth 20
```

Poll the report until lifecycle_state is REVIEW_REQUIRED. Its severity is a deterministic heuristic based on the number of affected services and sampled request errors. Observed impact includes real anomaly counts, peak detector score and sampled error requests; customer or financial impact is unknown. The report includes the investigation diagnosis, ranked hypotheses, topology candidates, evidence references, contrary/missing evidence, timelines, recommended diagnostics, manual remediation suggestions and limitations. Evidence citations refer to collected evidence IDs and source references in the persisted investigation.

Each human review supplies the report's current review_version and a rationale. The database locks the incident row, checks the expected version, and appends an immutable event in the same transaction. Competing or stale decisions return HTTP 409. A diagnosis correction is labelled human-corrected and retains the original investigation in its checkpoints. Corrected diagnoses may cite scoped collected evidence, and their new recommendation has a distinct ID. A recommendation can receive one terminal approval or rejection.

```powershell
function Invoke-IncidentReview($action, $fields) {
    $current = Invoke-RestMethod "$path/report" -Headers $reviewHeaders
    $body = @{action=$action; expected_version=$current.review_version; rationale='Reviewed incident evidence'}
    if ($fields) {
        foreach ($key in $fields.Keys) { $body[$key]=$fields[$key] }
    }
    Invoke-RestMethod -Method Post "$path/reviews" -Headers $reviewHeaders -ContentType 'application/json' -Body ($body | ConvertTo-Json -Depth 10)
}
$report = Invoke-RestMethod "$path/report" -Headers $reviewHeaders
Invoke-IncidentReview 'approve' @{recommendation_id=$report.suggested_remediation[0].id}
Invoke-IncidentReview 'acknowledge' $null
Invoke-IncidentReview 'resolve' $null
Invoke-IncidentReview 'close' $null
Invoke-RestMethod "$path/audit" -Headers $reviewHeaders
```

Other review actions are alternatives to approval and closure. Before resolution, use one of the following when appropriate:

```powershell
$report = Invoke-RestMethod "$path/report" -Headers $reviewHeaders
Invoke-IncidentReview 'reject' @{recommendation_id=$report.suggested_remediation[0].id}
Invoke-IncidentReview 'request_more_evidence' $null
# After another terminal investigation round, a reviewer can correct a diagnosis.
Invoke-IncidentReview 'correct_diagnosis' @{correction=@{cause='unknown'}}
```

A correction with a known cause requires a service in the investigation's scope. Optional evidence_ids must resolve to actual collected evidence in the current investigation. An approval records human intent only. There is no executable recovery or production mutation interface. If broker dispatch fails, the investigation remains queued and can be resumed using the existing investigation resume API.

## Exports and reviewed historical knowledge

```powershell
New-Item -ItemType Directory -Force reports/generated | Out-Null
Invoke-WebRequest "$path/report/export?format=json" -Headers $reviewHeaders -OutFile reports/generated/incident.json
Invoke-WebRequest "$path/report/export?format=markdown" -Headers $reviewHeaders -OutFile reports/generated/incident.md
$report = Invoke-RestMethod "$path/report" -Headers $reviewHeaders
$publication = Invoke-RestMethod -Method Post "$path/history-index" -Headers $reviewHeaders -ContentType 'application/json' -Body (@{expected_version=$report.review_version; rationale='Publish reviewed operational history'} | ConvertTo-Json)
Invoke-RestMethod "$base/document-jobs/$($publication.id)"
```

Publication is explicit and requires a resolved or closed incident, a completed investigation and a human decision or diagnosis correction on its current round. The report is stored as a versioned JSON historical incident with a reserved source key. The snapshot retains the event times and reviewed diagnosis and excludes raw audit rationale and checkpoint summaries. Existing background workers generate the embeddings. Repeating publication returns the durable job; repeating a failed job with the current version queues a retry. A ready report becomes searchable as a shared historical incident and has its normal source/version metadata. The historical investigation tool uses the existing observation-time cutoff.

## Evaluation isolation

The operational corpus may contain reviewed incidents. Evaluation retrieval is a separate logical corpus, restricted to a checked-in allowlist of the original four source keys **and their exact approved content checksums** (including known checkout line-ending variants). Even a changed version under the same source key cannot enter the evaluation corpus. The retrieval benchmark and investigation quality replay force this filter. The benchmark fingerprint detects changes in the eligible corpus. The held-out topology evaluation consumes exported inference signals and does not query the operational knowledge base.

For a dedicated evaluation service set `KB_EVALUATION_MODE=true` before starting the API and workers. This forces evaluation retrieval for every query, filters direct chunk and document reads, prevents reviewed-history publication and noncanonical document uploads, and blocks noncanonical queued indexing. The normal knowledge upload API also rejects recognizable top-level training and benchmark JSON fields and reserves the reviewed-incident namespace. Ground-truth directories are never mounted to the API or investigation worker. Do not manually upload benchmark labels or controller reports as operational documentation.

## API reference

All routes below use reviewer bearer authorization.

| Method and path | Purpose |
| --- | --- |
| GET /api/v1/incidents/{id}/report | Read the structured incident report and current review version |
| GET /api/v1/incidents/{id}/report/export?format=json | Download a JSON report |
| GET /api/v1/incidents/{id}/report/export?format=markdown | Download a Markdown report |
| POST /api/v1/incidents/{id}/reviews | Apply a typed human review action |
| GET /api/v1/incidents/{id}/audit?after=-1&limit=100 | Page through immutable audit events |
| POST /api/v1/incidents/{id}/history-index | Queue reviewed historical indexing |

The existing incident list accepts a lifecycle_state filter and exposes review_version and history_job_id. Existing status=open/closed remains the detector inactivity filter.

## Engineering concepts

The lifecycle is a finite-state machine with explicit edges. PostgreSQL row locks and an optimistic version prevent lost updates and duplicate terminal decisions. The append-only audit table has database triggers rejecting updates, deletes and truncation. A privileged database administrator retains schema-management capability. Reports are assembled using a repeatable-read snapshot of the incident, investigation and audit records. Human feedback and system evidence retain separate provenance. Reviewable suggestions never become tool calls.

## Testing

Run from the repository root using the existing locked Python environment.

```powershell
uv sync --locked --project backend --group knowledge
uv run --locked --project backend pytest -c backend/pyproject.toml
docker compose up -d --wait db redis
docker compose run --rm migrate
$env:RESOLVEAI_RUN_INCIDENT_INTEGRATION = '1'
uv run --locked --project backend pytest -c backend/pyproject.toml tests/test_incident.py tests/test_incident_integration.py
```

If uv is unavailable but backend/.venv already exists, replace the pytest invocation with `& backend/.venv/Scripts/python.exe -m pytest -c backend/pyproject.toml` followed by any requested test paths. For Bash use `export RESOLVEAI_RUN_INCIDENT_INTEGRATION=1`. Keep credentials, exports under reports/generated, training datasets, model artifacts, database volumes and model caches outside Git.

## Observed Module 9 verification

- Backend regression suite with PostgreSQL, Redis, knowledge, retrieval, ML, investigation and incident integration checks enabled: 93 passed, six opt-in testbed/frontend smoke checks skipped.
- Focused incident unit and integration suite: eight passed. Concurrent approval/rejection produced one successful decision and one HTTP 409. Tests covered all lifecycle transition pairs, stale review versions, reviewer identity, evidence-scoped corrections, another investigation round, report download and history publication.
- Migration from an actual prior 0007 schema: existing uninvestigated, completed and queued incidents became DETECTED, REVIEW_REQUIRED and INVESTIGATING respectively; three initial audit events were created. The migrated audit table rejected UPDATE, DELETE and TRUNCATE.
- A fresh isolated Docker timeout episode generated 24 requests, 72 logs, 184 spans and nine metric intervals. The real ingestion API inserted 340 records with zero rejections. The trained detector scored 54 windows, generated 25 anomalies and opened one incident.
- The Docker investigation worker completed an offline deterministic investigation with a supported payment downstream_timeout diagnosis. An authenticated operator approved its recommendation, acknowledged, resolved and closed the incident. Eight audit events were persisted including historical publication.
- Exported actual report files are reports/generated/module9-incident.json and reports/generated/module9-incident.md. The Docker knowledge worker used the cached real BAAI/bge-small-en-v1.5 encoder and completed the historical indexing job. Operational keyword retrieval returned ten matching reviewed-history chunks; evaluation-only retrieval returned zero. The frozen corpus integration test also allowed a canonical source while excluding a changed version of that source. A rebuilt API in evaluation mode hid the operational chunk and indexing job, returned no operational search results, and rejected reviewed-history publication.
- The dependency lockfile was checked successfully. No new dependencies were introduced. The review module requires local reviewer credentials but does not require an LLM key or additional training. Optional sandbox recovery is left out of this module; recommendations are manual operator suggestions.
