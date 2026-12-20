# Retrieval and grounded knowledge chat

Module 6 connects the versioned knowledge base to four interchangeable retrieval strategies.
The API and knowledge worker use CPU Sentence Transformers, PostgreSQL and pgvector.
The frontend offers a Knowledge chat page with strategy selection, service and document-type
filters, top-k, parent context and a streaming response.

## Start and index the corpus

From the repository root with Docker Desktop running, copy the example environment file
if needed and start the stack:

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
docker compose --profile knowledge up --build --wait api worker knowledge-worker frontend
Push-Location backend
& '.\.venv\Scripts\python.exe' -m app.knowledge_cli
Pop-Location
```

If the host environment is missing, install the locked dependencies using
`uv sync --locked --project backend --group knowledge`. On Bash, run the seed command
as `(cd backend && uv run --locked python -m app.knowledge_cli)`. Check the returned
job IDs using `GET /api/v1/document-jobs/{id}` and wait until all four are ready.
The seed manifest includes a canonical UTF-8/LF runbook so its benchmark chunk IDs
are reproducible across Windows and Linux with the default 384-token chunk size and
64-token overlap. Existing uploaded documents retain their version history.

Open http://localhost:3000/knowledge using the configured frontend port. The operator
token field is required when TELEMETRY_API_TOKEN is configured. It is held only in
the browser component state and forwarded to the API for that request.

Indexing and the first V4 retrieval automatically download the pinned pretrained
models into the persistent cache. To prefetch both models during setup before opening
the chat page, run:

```powershell
docker compose exec -T api python -c "from app.knowledge_embedding import encoder; from app.rag_retrieval import cross_encoder; encoder(); cross_encoder(); print('Retrieval models ready')"
```

The loaders reuse the cached weights on subsequent runs. No model training or
fine-tuning is required.

## Strategies and debug API

- V1 ranks exact pgvector cosine similarity from the pinned BGE-small query encoder.
- V2 ranks English PostgreSQL full-text matches by ts_rank_cd using the GIN-indexed
  search vector. Optional deterministic query rewriting removes common question words,
  expands common acronyms and creates an OR keyword query.
- V3 fuses dense and lexical ranks using reciprocal rank fusion with constant 60.
- V4 reranks the fused candidates with cross-encoder/ms-marco-MiniLM-L6-v2 at revision
  233902d25c440f23af6f7d6e94d2946bac0bee0a. Models download automatically.

Uploads and updates accept optional service_name and document_type metadata. Types are
runbook, incident, documentation and other. Existing documents receive compatible defaults
through the migration. Both retrieval channels filter the newest ready compatible version
of each document before ranking. Shared documents use service_name=shared; a service filter
is an exact match. The authorized operator token governs all knowledge access.

```powershell
$base = 'http://127.0.0.1:8000/api/v1/rag'
$body = @{query='How do I investigate a payment timeout?';strategy='v4';top_k=5;document_type='runbook';parent_child=$true} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$base/retrieve" -ContentType 'application/json' -Body $body
Invoke-RestMethod -Method Post -Uri "$base/chat" -ContentType 'application/json' -Body $body
$body | curl.exe -N -X POST "$base/chat/stream" -H "Content-Type: application/json" --data-binary '@-'
```

Supply the bearer header on protected endpoints. Retrieve returns
candidate counts, rewritten queries, original ranks and scores, final hits, optional
expanded chunks, corpus fingerprint, latency and cache-hit status. Resolve individual
citation IDs via `GET /api/v1/rag/chunks/{chunk_id}` until their parent document is deleted.
Historical ready versions remain resolvable.

The bounded in-process cache keys the retrieval options, pinned models and a fingerprint
of scoped ready versions. A repeatable-read snapshot makes the fingerprint and retrieval
consistent. New ready versions, metadata revisions and deletion invalidate the affected
scope. Identical content is removed before top-k selection. Parent-child expansion uses
the matched section in the same document version, heading and page and returns nearby
child chunks with their actual identifiers. The context budget counts tokens using the
pinned BGE tokenizer over serialized evidence; provider tokenizers may count differently.

## Provider configuration

Default RAG_PROVIDER=offline uses a deterministic extractive response from the eligible
passages, with its mode and limitations displayed. For a real cloud provider set
RAG_PROVIDER=cloud, RAG_CLOUD_URL to an OpenAI-compatible API base URL,
RAG_CLOUD_MODEL and RAG_CLOUD_API_KEY. For Ollama set RAG_PROVIDER=ollama,
RAG_OLLAMA_URL (Docker Desktop default http://host.docker.internal:11434) and
RAG_OLLAMA_MODEL to a model available on the local Ollama service. Recreate the API
after changing these settings. Cloud mode sends the selected evidence to the configured
provider. Keep keys in .env.

Gemini can be configured through Google's OpenAI-compatible endpoint. An example local
`.env` configuration is:

```dotenv
RAG_PROVIDER=cloud
RAG_CLOUD_URL=https://generativelanguage.googleapis.com/v1beta/openai/
RAG_CLOUD_MODEL=gemini-helium
RAG_CLOUD_API_KEY=<your-local-api-key>
```

Select a model available to your account and verify it supports structured output. Obtain
the key from Google AI Studio. The key is required only for cloud generation; retrieval,
the benchmark and the deterministic offline mode work without it. Recreate the API with
`docker compose up -d --force-recreate api` after changing the environment. See
[Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai).

Retrieved content is passed as untrusted JSON evidence separate from system instructions.
Providers receive no tools. Their structured output is bounded and validated; each citation
must identify a context chunk with an exact excerpt. The server rechecks the cited chunk's
text and source metadata in PostgreSQL and checks the corpus fingerprint before returning
an answer. No eligible evidence, invalid citations, stale evidence or provider failures
produce an abstention. The default dense and reranker evidence thresholds are configurable.
Citation verification establishes source identity and exact excerpts; semantic support of
a generated claim remains an operator review concern.

The SSE endpoint first sends a status event, then streams answer deltas after full citation
verification and ends with a structured final event. Raw unverified provider tokens are
buffered before release. The dashboard renders the text and citation excerpts as plain
text and can cancel a request.

## Reproduce retrieval evaluation

`evaluation/retrieval_questions.json` contains 50 manually reviewable questions with
explicit relevant chunk IDs, source keys and headings. The benchmark checks all labels
against the indexed corpus before measuring. Keep the default corpus configuration and
avoid concurrent indexing while benchmarking.

Generate a separate initial benchmark automatically from the current indexed knowledge
base. The generator uses deterministic heading-based question templates and associates
each question with actual chunk IDs from its source section. This produces a versioned
JSON artifact with a corpus fingerprint, generator version, benchmark content hash and
per-question `review_status: provisional`. Review each question and its cited section,
correct the question or relevant chunk IDs as necessary, and mark a question reviewed
only after that check. The generated labels are provisional; template-derived questions
can favor exact keyword matches. The manually authored set is also pending human review.

```powershell
Push-Location backend
& '.\.venv\Scripts\python.exe' -m app.rag_benchmark --generate-questions
& '.\.venv\Scripts\python.exe' -m app.rag_benchmark --questions ../artifacts/retrieval/generated_questions.json --output ../artifacts/retrieval/generated_evaluation.json --top-k 5
Pop-Location
```

If a corpus changes, regenerate the provisional dataset before evaluating it. The report
records the question file hash, benchmark version and review status. Both generated files
live under the ignored artifacts directory. The versioned manually authored question
file remains the source-controlled comparison set.

```powershell
Push-Location backend
$env:HF_HOME = (Join-Path (Resolve-Path ..) '.cache/huggingface')
$env:OMP_NUM_THREADS='2'
$env:MKL_NUM_THREADS='2'
& '.\.venv\Scripts\python.exe' -m app.rag_benchmark --top-k 5
Pop-Location
```

Bash equivalent from the root is
`(cd backend && HF_HOME=../.cache/huggingface OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 uv run --locked --group knowledge python -m app.rag_benchmark --top-k 5)`.
The benchmark launches each method in a separate process, warms the models, disables
the retrieval cache and measures Recall@K, reciprocal rank, binary nDCG, wall latency
(mean, median, p95), warmup, process CPU seconds and peak process RSS. RSS includes Python
and native model memory; database-server resource usage is outside that process measure.
It writes the per-question rankings and pinned model revisions to
`artifacts/retrieval/evaluation.json`. Use the report's corpus and question hashes to
compare runs. The corpus is small and the questions are authored for the local testbed;
the measured results describe this benchmark only.

## Test and clean up

```powershell
Push-Location backend
& '.\.venv\Scripts\python.exe' -m pytest -m "not integration and not smoke and not testbed and not telemetry and not ml_integration and not knowledge_integration and not rag_integration"
Pop-Location
docker compose --profile test run --build --rm -e RESOLVEAI_RUN_RAG_INTEGRATION=1 -e RESOLVEAI_RUN_KNOWLEDGE_INTEGRATION=1 -e RESOLVEAI_RUN_ML_INTEGRATION=1 smoke pytest -m "integration or smoke or ml_integration or knowledge_integration or rag_integration"
docker compose --profile testbed run --build --rm -e RESOLVEAI_RUN_TESTBED=1 telemetry-check pytest -m "testbed or telemetry"
docker compose exec -T api alembic check
docker compose --profile knowledge --profile test --profile testbed --profile ml down
```

Keep the environment file, API keys, downloaded model caches, database volumes and
generated benchmark outputs outside Git. Commit the manually reviewable labels, corpus,
source code, migrations, documentation and tests. The existing lockfile remains compatible
with the pinned dependency group used for retrieval.

## Measured benchmark (2026-12-20)

The evaluation ran against 17 actual indexed chunks from four seed documents in PostgreSQL,
with 50 manually authored questions, top-k 5, real pinned CPU models, two CPU threads and
the retrieval cache disabled. Each method ran in a separate warmed Windows Python process.

| Method | Recall@5 | MRR@5 | nDCG@5 | Mean ms | p50 ms | p95 ms | CPU seconds | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V1 dense | 0.960 | 0.861 | 0.885 | 46.94 | 43.58 | 71.09 | 2.56 | 487.85 |
| V2 keyword | 0.940 | 0.803 | 0.839 | 10.58 | 9.50 | 18.00 | 0.22 | 83.40 |
| V3 hybrid | 0.980 | 0.857 | 0.889 | 84.21 | 82.64 | 99.49 | 4.44 | 487.75 |
| V4 hybrid + rerank | 0.980 | 0.910 | 0.928 | 1517.85 | 1308.81 | 2156.40 | 125.94 | 643.16 |

V4 placed the labelled chunks higher in the returned ranking. V3 and V4 each retrieved
49 of the 50 labelled chunks within five results. Reranking increased latency and model
memory. V2 achieved the lowest query latency on this corpus.

Question file SHA-256: `661d17d57fd52ecaa01775116c359af791d53ba3df2238ee8f6e01856e0909a1`.
Corpus fingerprint:
`92b5a8d6c9daf2c6bd968702d69ddaf5020351564625e4bfd39ea26291e38041`.
The generated report in artifacts/retrieval/evaluation.json contains all 200 ranked
question-method observations and warmup measurements.

### Automatically generated benchmark retest

The generator produced 50 questions from the same 17 indexed chunks and generated
the same artifact byte-for-byte on a repeat run. Every generated question is marked
provisional. Both the generated question file and its measured evaluation are recorded
under artifacts/retrieval/generated_questions.json and
artifacts/retrieval/generated_evaluation.json.

| Method | Recall@5 | MRR@5 | nDCG@5 | Mean ms | p50 ms | p95 ms | CPU seconds | Peak RSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| V1 dense | 0.880 | 0.710 | 0.753 | 130.38 | 121.83 | 190.66 | 6.28 | 485.90 |
| V2 keyword | 1.000 | 0.940 | 0.956 | 18.01 | 15.84 | 31.15 | 0.34 | 83.28 |
| V3 hybrid | 0.940 | 0.817 | 0.848 | 133.99 | 131.43 | 170.31 | 6.53 | 486.16 |
| V4 hybrid + rerank | 1.000 | 0.990 | 0.993 | 2461.39 | 2815.64 | 3134.03 | 209.05 | 646.16 |

Benchmark version: `6b2212687374c5f4f50f5bee45ee49da288a6ecfae5d3fec252b441966f50d3f`.
The provisional templates include section headings in their questions, which favors
lexical matching. These are exploratory observations. An Ollama image download was in
progress during this retest, so the recorded latencies reflect that concurrent workload.

## Module 6 implementation report

The migration adds service and document-type metadata to knowledge revisions. The
retrieval engine uses exact cosine search, indexed full text, rank fusion and a pinned
cross-encoder. The verified answer layer provides deterministic offline extraction,
configurable OpenAI-compatible and Ollama contracts, structured citations and abstention.
The frontend streams verified responses from the API with scoped retrieval options.

Created files:

- backend/app/rag_retrieval.py, backend/app/rag_answer.py, backend/app/rag_api.py,
  backend/app/rag_benchmark.py
- backend/migrations/versions/0006_retrieval.py
- tests/test_rag.py, tests/test_rag_integration.py
- evaluation/retrieval_questions.json, knowledge/retrieval-runbook.md
- frontend/app/knowledge/page.tsx, frontend/app/api/knowledge/chat/route.ts
- docs/retrieval.md

Updated files:

- .env.example, README.md, compose.yaml, docs/roadmap.md, docs/knowledge.md
- backend/app/knowledge_api.py, backend/app/knowledge_cli.py, backend/app/knowledge_models.py,
  backend/app/knowledge_store.py, backend/app/main.py, backend/app/settings.py, backend/pyproject.toml
- knowledge/sources.json, frontend/components/navigation.tsx

The locked dependency check succeeded. The final host suite passed 65 tests with six
networked Compose-only tests deselected (60 unit and five database integration tests).
The Docker regression suites passed 11 integration and smoke tests, including the two
retrieval integration cases, real PostgreSQL/Redis, dashboard, ML, testbed and ingestion
checks. This covers all 71 unique collected tests. Alembic found no schema drift. Host
Next.js typecheck and build and the final Docker frontend build succeeded.

The original verification completed real embedding and reranking model downloads and
200 retrieval evaluations. Cloud credentials were unconfigured and the local Ollama endpoint was unavailable at that time.
Their HTTP request/response contracts were tested with explicitly deterministic fixtures;
real provider generation remains dependent on an operator-configured endpoint and model.

The final Compose API returned five scoped hits for each strategy on a payment-timeout
question, including real cross-encoder scores for V4. Repeating V4 produced a cache hit.
The frontend knowledge page returned HTTP 200, and its streaming proxy returned four
answer deltas followed by a final offline answer with one verified citation and 312 context
tokens. The citation ID resolved to the actual version, heading and exact evidence excerpt
in PostgreSQL. An unrelated cheesecake question produced an abstention.

The follow-up implementation added the deterministic benchmark generator, provider
limitation deduplication and three unit tests to tests/test_rag.py, with 68 host tests
passing (63 unit, five database integration) and six Compose-only tests deselected.
All six Compose smoke and private testbed/telemetry tests passed again; Alembic found
no schema drift. The current total is 74 unique test cases. The regenerated benchmark
completed using real CPU weights and the offline API/stream/cache/provenance smoke check
passed again.

A real Ollama test was also performed on CPU using the official Docker image
and qwen2.5:0.5b (model ID a8b0c5157701). The backend retrieved an actual payment-timeout
runbook section, sent the evidence to the local model, received valid structured JSON
with one citation, verified the exact supporting excerpt against PostgreSQL and returned
a grounded answer. The model repeated one limitation, so the answer layer now deduplicates
limitations. The test model cache is local to Docker.

A second real Ollama request through the streaming API produced a citation or excerpt
that failed verification. The API returned a streamed abstention with zero citations.
That outcome confirms that the verification boundary rejects unsupported model output
even when a real local model supplies it. The small model's answer quality varies;
the successful verified generation and rejected generation are both observed results.

For a future local Ollama run, use the existing cached model volume:

```powershell
docker run -d --name resolveai-ollama -p 127.0.0.1:11434:11434 -v resolveai-module6-ollama-models:/root/.ollama ollama/ollama:latest
```

Set RAG_PROVIDER=ollama, RAG_OLLAMA_URL=http://host.docker.internal:11434 and
RAG_OLLAMA_MODEL=qwen2.5:0.5b in the local .env, then recreate the API. The model is
a small functional CPU smoke-test model. Larger models may produce more useful answers
but require additional memory and compute. A real Gemini test still requires a configured
cloud key and model.

### Git review

Run `git status` and `git diff` before staging to inspect the file list and modified
lines. After explicitly staging the intended source files, run `git diff --cached`
to inspect precisely what the commit will contain and `git diff --cached --check`
to catch whitespace problems. `git check-ignore .env` should print .env and
`git ls-files -- .env` should produce no output. Store real credentials in the ignored
local .env and use placeholders in .env.example. Model downloads, database volumes and
the generated benchmark artifacts stay out of the commit.
