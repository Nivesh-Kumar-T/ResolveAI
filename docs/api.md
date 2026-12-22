# API documentation

## Interactive OpenAPI

The running FastAPI service publishes the authoritative OpenAPI schema at `http://localhost:8000/openapi.json` and the interactive Swagger UI at `http://localhost:8000/docs`. The versioned application routes use `/api/v1`. Health routes are `/health/live` and `/health/ready`.

The canonical request and response definitions live beside each router under `backend/app/`. This guide groups the implemented contracts; use the live schema for field-level details matching the checkout you run.

## Route groups

| Area | Main routes | Access and behavior |
| --- | --- | --- |
| Service status | `GET /api/v1/status`, `GET /health/live`, `GET /health/ready` | Read-only health and version response. Readiness checks PostgreSQL/pgvector and Redis. |
| Telemetry | `POST /api/v1/telemetry/ingest/{source}`, `GET /api/v1/telemetry/logs`, `/metrics`, `/traces`, `/stats` | Optional configured bearer token for ingestion; bounded batches, idempotent receipts and filtered queries. |
| Detection | `GET /api/v1/detector/status`, `GET /api/v1/anomalies`, `GET /api/v1/incidents` | Read-only detector status and observed model output. |
| Knowledge | `POST /api/v1/documents`, `GET /api/v1/documents`, `GET /api/v1/document-jobs/{id}`, `PUT/DELETE /api/v1/documents/{id}` | Upload validation, role/token checks, background indexing and document versioning. |
| Retrieval/chat | `POST /api/v1/rag/retrieve`, `POST /api/v1/rag/chat`, `POST /api/v1/rag/chat/stream`, `GET /api/v1/rag/chunks/{id}` | Evidence-grounded answer, retrieved chunk citations and streaming events. |
| Investigation | `/api/v1/incidents/{id}/investigations`, `/api/v1/investigations/{id}`, evidence and event routes | Starts and observes bounded checkpointed investigations; event stream uses SSE. |
| Topology | `GET /api/v1/incidents/{id}/topology` | Incident-scoped observed trace dependencies, edge measurements, evidence limitations and candidate scores. |
| Human review | `/api/v1/incidents/{id}/reviews`, `/audit`, `/report`, `/report/export` | Authenticated reviewer actions, expected-version checks and append-only audit records. Approval does not run remediation. |
| Evaluation | `GET /api/v1/evaluation` | Aggregate allowlisted results only. Held-out labels and raw predictions are kept private. |
| Local testbed | Demo/control routes documented in `docs/dashboard.md` | Only registered in local test mode; disabled by production/public overlays. |

## Local verification

```powershell
Invoke-RestMethod http://localhost:8000/health/ready
Invoke-RestMethod http://localhost:8000/api/v1/status
Start-Process 'http://localhost:8000/docs'
```

In production, configure HTTPS, authentication, allowed origins and credentials using [security](security.md) and [deployment](deployment.md). Do not copy real tokens into this guide or screenshots.
