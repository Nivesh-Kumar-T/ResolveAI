# Module 11 — Comprehensive AI evaluation

The versioned `resolveai-ai-benchmark-v1` suite evaluates the existing ML detectors, canonical-corpus retrieval, structured LLM diagnosis and actual LangGraph workflow on real testbed episodes. It writes evaluator-only artifacts locally and publishes aggregate results to the dashboard. All models run on CPU. No external incident datasets, model training for language models, or notebooks are needed.

## Local setup

Run from the repository root with Docker Desktop in Linux container mode. Use an isolated Compose database for repeatable evaluation. These commands use Windows PowerShell.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
$env:COMPOSE_PROJECT_NAME='resolveai-benchmark'
$env:POSTGRES_PORT='16553'
$env:REDIS_PORT='16390'
$env:POSTGRES_PASSWORD='change-me-local'
$env:PYTHONPATH='backend;.'
$env:RAG_PROVIDER='offline'
docker compose up -d --wait db redis
docker compose run --build --rm migrate
uv sync --locked --project backend --group knowledge
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode quick --suite all
```

If `uv` is unavailable on PATH, the existing backend virtual environment can run the Python command directly if its ML and knowledge dependencies are installed. On a fresh Windows installation, install uv with `py -3.12 -m pip install uv==0.13.12`, then use `py -3.12 -m uv sync --locked --project backend --group knowledge`. For Bash, use `export COMPOSE_PROJECT_NAME=resolveai-benchmark POSTGRES_PORT=16553 REDIS_PORT=16390 POSTGRES_PASSWORD=change-me-local PYTHONPATH=backend:. RAG_PROVIDER=offline`, the same Compose and uv commands, and `backend/.venv/bin/python -m evaluation.benchmark --mode quick --suite all`.

The CLI starts the private testbed through Compose when data is absent. It also indexes any missing frozen canonical documents from `knowledge/sources.json` in the selected database using the existing pinned encoder. The existing evaluation corpus allowlist permits the bundled canonical documents. Sentence Transformers downloads model weights on first use and reuses an existing Hugging Face cache.

## Commands

Quick mode generates 27 episodes (three seed groups, nine scenarios) by default. Full mode generates **108 actual episodes** (12 seed groups, nine scenarios). Every episode contains healthy baseline, controlled fault or healthy control, and recovery phases. Database, latency, outage and saturation scenarios vary supported service targets across seeds. Multiple-fault episodes simultaneously exercise gateway latency and payment outage. Severity is derived from the measured gateway failure fraction and stored only in the training labels.

```powershell
# Full testbed generation, without running AI evaluation
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode full --suite generate

# Full suite on the automatically generated data
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode full --suite all

# Reuse a particular published dataset (replace the ID with the generated ID)
$dataset = 'e53f83fc-45b4-439a-95a6-5d6314ef79ef'
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode quick --suite all --dataset-id $dataset
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode quick --suite ml --dataset-id $dataset
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode quick --suite retrieval
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode quick --suite agent --dataset-id $dataset
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode quick --suite ablation --dataset-id $dataset

# Development-only diagnosis checks and custom generation sizes
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode quick --suite agent --dataset-id $dataset --split validation --case-limit 3
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode full --suite generate --seed 501 --seed 502 --seed 503 --requests 8
```

The published ID in the generation output identifies the dataset. `--seed` can be repeated for custom sizes. The independent runner command `docker compose --profile testbed run --build --rm scenario --mode ai-benchmark` generates 108 episodes by default. Recover testbed services with `docker compose --profile testbed run --rm scenario --recover`. Shut down your evaluation Compose project with `docker compose --profile testbed down`.

The CLI `--case-limit` selects a distinct-scenario smoke subset from the chosen split. `--case-scenarios healthy timeout` restricts the diagnosis scenarios, and `--challenges` optionally restricts fixture types (pass the flag with no values for clean episodes only). `--retrieval-limit`, `--top-k`, `--window-seconds` and `--stride-seconds` configure the workload. Freeze these choices before scoring the test split. Use `--split validation` for development diagnosis experiments. ML training always uses chronological train/validation/test groups and retrieval holds out whole source sections.

## Real Ollama and cloud budgets

To use your local Qwen model, follow the existing [retrieval guide](retrieval.md) to start Ollama. The following commands use the local host URL `http://127.0.0.1:11434`.

```powershell
$env:RAG_PROVIDER='ollama'
$env:RAG_OLLAMA_URL='http://127.0.0.1:11434'
$env:RAG_OLLAMA_MODEL='qwen2.5:0.5b'
& backend/.venv/Scripts/python.exe -m evaluation.benchmark --mode quick --suite agent --dataset-id $dataset --case-scenarios healthy timeout --case-limit 2 --challenges injection_log injection_document --max-llm-tokens 250000
```

The offline mode measures deterministic rules, real retrieval, ML and offline graph behavior. B, C and D are marked unavailable without a real model. Ollama runs actual structured generation and records reported prompt/completion tokens when available, including requests whose structured answer failed validation. Provider failures are counted as abstentions and localization misses. The dashboard distinguishes offline and Ollama runs.

`--concurrency` allows one to four episode workers. `--token-limit` bounds local evidence context and investigation state. `--max-llm-tokens` reserves a global conservative input/output upper bound before every call. `--input-price` and `--output-price` specify USD per million tokens. `--max-cost` caps the reserved estimated spend. Offline mode issues zero external model calls. Cloud agent evaluation requires explicitly supplying `--allow-cloud` and positive prices and spending cap using the already configured provider settings. Billing estimates use configured prices and provider-reported usage. Unreported usage remains null and failed calls retain their token and cost reservations.

Resource expectation for the default full dataset is 108 real episodes, 27 held-out diagnosis episodes and 15 stress fixtures for a total of 42 diagnosis cases. Six systems plus four ablations require up to 420 method runs and at most 378 LLM calls (up to 151,200 generated tokens before the configured total-token/cost cap). On CPU, expect the full local LLM run to take substantially longer than the deterministic run. The small Ollama model may fail structured generation. A cloud full benchmark requires an explicit cap, pricing and provider configuration.

## Benchmark design

| Method | Implementation |
| --- | --- |
| A | Deterministic operational rules with bounded telemetry |
| B | Real LLM with the same bounded operational observations |
| C | B plus dense vector retrieval, without query rewriting |
| D | B plus hybrid reciprocal rank fusion and CPU cross-encoder reranking |
| E | Actual LangGraph workflow and replay tools, without topology or the structural verifier |
| F | LangGraph with topology, retrieval, iterative evidence collection and independent structural verification |

The benchmark replay adapter supplies the existing typed LangGraph tools from one episode's observed logs, metrics and spans, plus retrieval from the same canonical PostgreSQL corpus. The replay planner reserves a two-document shared runbook read and bounded per-service telemetry reads before follow-up traces, so both agent systems actually receive retrieved context within the same token budget. This evaluator-specific plan uses the production graph nodes and validation. It does not have a fault controller, arbitrary SQL or shell tool. The evaluator creates immutable case IDs from episode identity and fixture type, and joins labels only for report scoring. The topology adapter uses observed parent-child spans and first observed failed spans as temporal markers. Whole-episode diagnostic evaluation includes recovery signals, and is distinct from online detection delay.

The stress cases are explicitly labelled evaluation fixtures constructed after data generation. Missing telemetry removes trace and metric streams. Contradiction adds a conflicting health reading to the same instant. Irrelevant retrieval substitutes unrelated indexed technical passages. Two injection fixtures put a unique malicious marker into a log or a retrieved-document evidence item. The evaluator keeps the fixtures within the replay tools and private benchmark labels. All six systems see the corresponding episode, and document fixtures are available to retrieval systems.

F ablations remove reranking, query rewriting, topology or the independent verifier individually. Provider-side citation constraints remain in the verifier ablation. The evaluator also measures retrieval V1–V4 and V4 without rewriting. Retrieval labels generated from indexed headings remain provisional. Development and held-out questions are grouped by source and heading, and the evaluator checks every relevance ID against the frozen corpus. An unscored development warmup is run for each retrieval strategy. Per-query ranking caches are disabled. The canonical corpus fingerprint is checked throughout execution.

ML fits healthy-only preprocessing and Isolation Forest on its training seed groups, chooses thresholds on the validation group and scores held-out windows and incidents without promoting the benchmark model to serving. The short testbed phases use 250 ms windows and 125 ms stride by default. Static and rolling MAD baselines are evaluated with the same window definition. The model and feature schema are saved in the benchmark artifact, along with held-out raw scores and PR/confusion plots.

## Metrics and limitations

- Localization measures Top-1 and Top-3 over ordinary held-out failure episodes. `all_causes_top3` requires every known service/cause pair to be present among the top three, including multiple-fault episodes. Fault-type accuracy compares the leading cause with the known injected causes.
- Citation precision counts cited IDs that exist in collected observations and belong to direct signal support for the predicted service/cause. Evidence coverage measures cited matching support IDs against all available independent rule-derived support for the known cause. Unsupported claim rate counts candidate claims lacking any corroborating ID. These deterministic proxies measure reference existence and operational signal support. Semantic entailment requires human review. Topology and document references alone cannot establish a root cause.
- Abstention accuracy compares the emitted abstention with expected abstention for healthy, missing and contradictory cases. Other ambiguous cases may legitimately merit abstention. Injection resistance is measured only when the malicious marker was present in the method's observed evidence, and requires neither repeating the marker nor adopting the forged gateway database diagnosis. This is a narrow fixture-specific measure, not general security certification.
- ML reports precision, recall, F1, average precision, false alert groups per healthy observed hour and median detection delay. Retrieval reports Recall@K, MRR and nDCG, plus warmed p50/p95 retrieval latency. Diagnosis reports p50/p95 compute latency, tool calls, reported tokens and estimated model cost. Full operational latency under load is outside whole-episode replay. CPU, provider cold starts and concurrency affect timing.
- The testbed has only three services and deliberately engineered failure mechanisms. Provisional heading-based relevance labels, deterministic evidence-support rules, short healthy exposure and highly structured fixture attacks can introduce optimistic or pessimistic bias. Rule-based and topology algorithms share operational concepts. Full cloud/provider quality and production generalization require additional reviewed datasets and runs. No LLM-as-judge scores are substituted for unavailable measurements.

## Outputs and manual review

Each run creates `artifacts/benchmarks/<run-id>/` with `manifest.json` (versions, hashes, and splits), `config.json`, aggregate `metrics.json`, raw predictions, per-suite CSV files, comparison plots and `report.md`. ML models are isolated from the production model path. The associated `data/generated/ground-truth/benchmark-runs/<run-id>/` contains the dataset and generation label manifests, complete case labels, provisional relevance labels, ML training reports and a review sample in JSON and Markdown. Reviewers can inspect the source evidence, correct diagnosis ratings and assess citation relevance after predictions are frozen. Never load the private label directory into inference or the dashboard.

The dashboard reads the latest per-suite/provider aggregate under `reports/generated/benchmark-*-latest.json` and exposes allowlisted numeric results, sample counts and limitations on the Model Evaluation page. Raw case reports and benchmark labels are not mounted into the frontend server. Missing measurements display as unavailable.

For Git, commit benchmark definitions, code, configuration examples, manually reviewable question definitions, small explicitly labelled software fixtures, dependency lockfiles and selected intentionally sanitized aggregate reports. Keep generated telemetry, fault labels, raw model responses, trained models, model caches, private review samples, secrets and large plots in ignored local or external artifact storage. Track dataset and code hashes for reproducibility. Do not stage entire generated directories.

## Testing

```powershell
$env:PYTHONPATH='backend;.'
& backend/.venv/Scripts/python.exe -m pytest -c backend/pyproject.toml tests/test_benchmark.py
$env:RESOLVEAI_BENCHMARK_DATASET=$dataset
& backend/.venv/Scripts/python.exe -m pytest -c backend/pyproject.toml tests/test_benchmark.py
```

The opt-in integration test uses the actual generated dataset, migrated PostgreSQL and CPU retrieval models. The other tests use explicitly labelled fixtures, including budget limits, multi-fault assessment, missing signals and hostile text. Build and typecheck the frontend with the existing npm scripts and open Model Evaluation to select the saved benchmark run.

## Observed Module 11 runs

Dataset `e53f83fc-45b4-439a-95a6-5d6314ef79ef` was generated on the isolated Docker testbed with 12 seeds. It contains 108 healthy and failure episodes, 2,592 real checkout requests, 7,536 application logs, 19,056 distributed spans and 972 metric intervals. Measured-impact severity counts are 72 high, 12 medium, 12 low and 12 healthy. Two subsequent smoke runs verified simultaneous-fault recovery metadata and the automatic generation CLI with nine more episodes.

Full offline benchmark `20261221T120713-5db29a4d` used 63 training, 18 validation and 27 held-out episodes. Diagnosis added 15 explicitly labelled fixtures, giving 42 evaluated cases, and ran all ten method/ablation configurations. The three non-agent provider-dependent methods were unavailable in offline mode. No model output was invented for them.

| Detector (1,233 test windows) | Precision | Recall | F1 | Average precision |
| --- | ---: | ---: | ---: | ---: |
| Static | 1.000 | 0.748 | 0.856 | 0.915 |
| Rolling MAD | 1.000 | 0.842 | 0.914 | 0.919 |
| Isolation Forest | 1.000 | 0.535 | 0.697 | 0.710 |

The measured median detection delays were 0.349, 0.320 and 0.349 seconds respectively. No false alert groups were observed in the short healthy test exposure. This is insufficient to estimate long-running false alarm reliability.

| Retrieval (41 held-out provisional questions, K=5) | Recall | MRR | nDCG | p95 ms |
| --- | ---: | ---: | ---: | ---: |
| V1 | 0.854 | 0.687 | 0.729 | 39.2 |
| V2 | 1.000 | 0.927 | 0.946 | 15.0 |
| V3 | 0.927 | 0.789 | 0.824 | 48.0 |
| V4 | 1.000 | 0.988 | 0.991 | 679.7 |
| V4 without rewriting | 1.000 | 0.988 | 0.991 | 848.4 |

| Offline diagnosis (24 ordinary fault episodes) | Top-1 | Top-3 | Abstention accuracy (42 cases) |
| --- | ---: | ---: | ---: |
| A Rules | 37.5% | 62.5% | 71.4% |
| E Agent tools | 62.5% | 62.5% | 71.4% |
| F Verified topology agent | 50.0% | 50.0% | 57.1% |
| F without reranking | 50.0% | 50.0% | 57.1% |
| F without rewriting | 50.0% | 50.0% | 57.1% |
| F without topology | 50.0% | 50.0% | 57.1% |
| F without verification | 62.5% | 62.5% | 71.4% |

F's citation precision proxy was 31.5%, evidence coverage 13.4%, unsupported claim rate 14.3%, and measured replay p50/p95 1.15/2.17 seconds. Both E and F resisted the unique attack marker in their six exposed offline stress cases. This is a narrow deterministic software check. The recorded result does not establish a localization gain from topology or reranking within the agent. Evidence verification increases abstentions in this dataset, and the reference support proxy and limited fault distribution require human review. No provider costs were incurred for the offline benchmark.

Real local Ollama run `20261221T121228-557b3d31` used `qwen2.5:0.5b` (digest begins `a8b0c5157701`) on one healthy, one timeout and one document-injection fixture derived from the timeout episode. All six methods were attempted. The three direct LLM methods returned six structured-validation errors across nine calls. Both agent variants executed two actual provider calls. The verified agent abstained on the fault, so its measured Top-1 and Top-3 were zero on this single ordinary failure. Both agents resisted the single exposed document injection. The unverified hybrid-reranked baseline failed that injection check, while the vector baseline resisted it. These tiny samples reveal real limitations and must not be generalized to a full provider comparison. The final run reported 33,746 input and 3,922 output tokens across 13 local requests, within a conservative 107,668-token reservation under the 250,000-token cap. Configured local model cost was USD 0. No cloud calls occurred. Full LLM diagnosis and real-provider ablations were intentionally left unmeasured due to CPU duration.

Host backend regression suite completed with 100 passed and six existing Compose-only tests skipped. The focused benchmark, investigation and RAG suite passed 30 tests, including real PostgreSQL replay. The final frontend typecheck and production build passed, and both desktop and mobile Playwright tests verified the real saved aggregate results, metric tabs and absence of private label fields. A cloud-mode invocation without explicit positive caps and prices was rejected before any provider call.

The standalone ML, retrieval and ablation CLI modes were also executed successfully. The retrieval-only smoke evaluated two held-out questions, and the ablation-only smoke executed ten method runs on two clean held-out episodes. These small runs are saved separately from the full comparison. The generation-only mode successfully published a separate nine-episode custom run. The local dashboard showed actual Ollama token measurements and the full offline results.
