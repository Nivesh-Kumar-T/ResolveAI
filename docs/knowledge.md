# Knowledge base

The knowledge profile runs a dedicated CPU Celery worker on the knowledge queue. The API
streams raw uploads into bounded storage and records a durable version/job before dispatch.
The worker extracts text, uses the pinned BGE tokenizer to produce overlapping chunks, and
stores normalized 384-dimensional embeddings. The model is BAAI/bge-small-en-v1.5 at revision
5c38ec7c405ec4b44b94cc5a9bb96e735b38267a. First indexing downloads the model automatically
through Sentence Transformers. Its cache lives in a Docker volume. No GPU is required.

## Start and seed

From the repository root, with Docker Desktop started and the root .env configured:

```powershell
docker compose --profile knowledge up --build --wait api worker knowledge-worker
Push-Location backend
& '.\.venv\Scripts\python.exe' -m app.knowledge_cli
Pop-Location
```

After a locked host sync creates backend/.venv, the command above bypasses PATH. If uv is installed on PATH, use `uv run --locked python -m app.knowledge_cli` from backend
in PowerShell or Bash. For a host installation from the repository root, run `uv sync --locked --project backend --group knowledge`.
The seed command reads knowledge/sources.json. It uploads project-authored runbooks and an
attributed PostgreSQL documentation summary with its license notice. The source keys remain
stable across repeated imports. The API returns job IDs.

## API usage

Requests use the existing telemetry bearer credential when configured. Production requires
the credential. Each upload is a raw byte body, with source_key, filename, license and optional
source_url query parameters. Service metadata and document type are also accepted as
service_name and document_type. The URL is provenance metadata and is never fetched by the API.
Supply the same source key on update. Use a distinct key for a distinct source.

```powershell
$base = 'http://127.0.0.1:8000/api/v1'
$job = Invoke-RestMethod -Method Post -Uri "$base/documents?source_key=local-example&filename=example.md&license=LicenseRef-Local" -ContentType 'text/markdown' -InFile knowledge/testbed-runbook.md
Invoke-RestMethod "$base/document-jobs/$($job.id)"
Invoke-RestMethod "$base/documents"
Invoke-RestMethod "$base/documents/$($job.document_id)/versions"
Invoke-RestMethod -Method Put -Uri "$base/documents/$($job.document_id)?source_key=local-example&filename=example.md&license=LicenseRef-Local" -ContentType 'text/markdown' -InFile knowledge/telemetry-runbook.md
Invoke-RestMethod -Method Delete -Uri "$base/documents/$($job.document_id)"
```

The upload body is capped at KB_MAX_UPLOAD_BYTES. Markdown, UTF-8 text, HTML, JSON objects
representing historical incidents and text-based PDFs are supported. Encrypted and oversized
PDFs are rejected. Image-only PDFs require a separate OCR workflow. HTML parsing ignores
scripts and other non-visible content. Treat all extracted content as untrusted data.

Jobs are queued, ready or failed. Poll the job URL. Failed jobs expose an error category
without source text or credentials. Repeat an identical upload to retry a failed job or
dispatch a queued job after a broker outage. Completed versions retain their indexed text
and citations while the raw payload is released. Deletion cascades to every version and
chunk. For retrieval of current knowledge, select the newest ready version for each document.

## Optional public GitHub sources

A local manifest entry may specify a repository, a full immutable commit SHA and a single
file path, as well as source_key and license. For example:

```json
{"source_key":"operator:approved-doc","repo":"OWNER/REPOSITORY","revision":"0123456789abcdef0123456789abcdef01234567","path":"docs/runbook.md","license":"MIT"}
```

Replace all illustrative values with an explicitly approved public repository, commit,
file and verified license. The CLI validates visibility using the unauthenticated GitHub API
and downloads only the named file from raw.githubusercontent.com. It refuses redirects,
private repositories, traversal paths and unpinned branches. The CLI has no crawler and
uses no GitHub credentials. Only the operator runs imports from GitHub. Use
`python -m app.knowledge_cli --manifest path/to/sources.json` with the configured backend
environment.

## Storage and engineering

The source key generates a stable document UUID. The revision number and content checksum
generate a revision UUID. The revision UUID and ordinal generate stable chunk UUIDs.
Repeated unchanged uploads return the existing job. Changed content or indexing metadata
creates a new revision. Unchanged chunk hashes reuse vectors from earlier compatible
revisions. Heading and page locators plus observed_at and source URL preserve provenance.
The migration adds a GIN index over a generated English tsvector and pgvector columns
for exact cosine retrieval. Module 6 adds hybrid ranking and reranking in the
[retrieval guide](retrieval.md).
Document locks and atomic writes keep retries and concurrent edits consistent.

## Verification

```powershell
& '.\backend\.venv\Scripts\python.exe' -m pytest -c backend/pyproject.toml tests/test_knowledge.py
docker compose --profile test run --build --rm -e RESOLVEAI_RUN_KNOWLEDGE_INTEGRATION=1 smoke pytest -m knowledge_integration
docker compose exec -T api alembic check
docker compose --profile knowledge --profile test --profile testbed --profile ml down
```

Keep the environment file, uploaded data, database volumes, model downloads and generated
outputs outside Git. The migration, dependency lock, original runbooks, licensed source
notices and tests belong in source control.

## Module 5 verification report (2026-12-20)

- The locked dependency resolution and Linux CPU image builds succeeded. The model revision
  above was downloaded and produced a normalized 384-dimensional vector on Windows and in
  the Compose knowledge worker.
- 49 host unit tests passed (9 integration tests deselected). The 9 Docker integration
  and smoke tests passed across the knowledge, PostgreSQL/Redis, ML, dashboard, testbed and
  telemetry suites. The three database integration tests also passed on the host against
  the isolated PostgreSQL container.
- Alembic upgrade and schema check succeeded. The initial manifest created three ready
  documents and seven chunks. Re-running it returned the same ready job identifiers.
- A real background indexing check created and revised a document, verified replay returned
  the existing version, confirmed both new chunks had 384-dimensional unit-normalized
  vectors, retrieved version history and verified cascading deletion through the API and
  database. The first polling attempt was interrupted by the regression suite recreating
  the API container. Repeating the live check after the API recovered passed.
- GitHub import uses mocked responses for the public/private and size/path tests. Live
  GitHub requests are performed by the repository operator using the explicit manifest.
- Text extraction does not implement OCR. Retrieval ranking, cross-encoder evaluation and
  investigation scope enforcement belong to later retrieval/investigation work.

Source files added: backend/app/knowledge_api.py, knowledge_cli.py, knowledge_embedding.py,
knowledge_models.py, knowledge_parse.py, knowledge_store.py, knowledge_tasks.py (all in the
same backend/app directory), backend/migrations/versions/0005_knowledge.py,
tests/test_knowledge.py, tests/test_knowledge_integration.py, docs/knowledge.md,
knowledge/sources.json, knowledge/testbed-runbook.md, knowledge/telemetry-runbook.md,
knowledge/postgresql-text-search.md and knowledge/LICENSE-postgresql.txt.

Existing files updated: .env.example, README.md, backend/Dockerfile, backend/app/main.py,
backend/app/settings.py, backend/app/worker.py, backend/migrations/env.py,
backend/pyproject.toml, backend/uv.lock, compose.yaml and scripts/dev.ps1.
