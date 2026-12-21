# Module 8 — Topology-aware root cause analysis

## Architecture and scoring

The scoped REST endpoint and LangGraph read-only tool share an analysis function. PostgreSQL supplies normalized spans and detected anomaly window timestamps. A NetworkX directed graph joins child spans and parent spans by the pair of trace ID and span ID. Cross-service parent-child links establish observed caller-to-callee dependencies. Repeated observations are aggregated into request counts, mean child-span latency, child errors, simultaneous parent and child errors, and correlated failing trace counts and references. Duplicate span IDs within a trace count once.

Unmatched client spans, orphan parents, services with absent server observations, query truncation and dependency cycles are surfaced. An absent edge is an incomplete observation when instrumentation or a downstream service is missing. All service nodes in the incident scope are retained, including disconnected services. The graph is computed from the current incident window and needs no new migration.

Candidate scores are weighted averages of five components in the range 0–1.

| Component | Default weight | Interpretation |
| --- | ---: | --- |
| Temporal | 0.15 | Relative order of first detected anomaly windows |
| Topology | 0.25 | Fraction of other affected services that can reach the candidate through observed caller-to-callee paths, excluding cyclic peers |
| Errors | 0.15 | Observed server-span error fraction |
| Trace | 0.40 | Bounded count of specific trace signals, with reduced weight for latency observations |
| Documentation | 0.05 | Retrieved scoped or shared runbook chunks containing terms relevant to the observed candidate cause |

Weights are normalized by their sum. Configure them via the JSON environment variable in .env.example. Setting topology to zero removes that component. The local latency heuristic uses 200 ms of server duration after subtracting the longest observed downstream client span, which is an approximation and can be affected by parallel work. Direct database failures, timeout/connection exceptions, invalid responses and local 503 responses provide fault-type signals. Capacity rejection and service unavailability can have indistinguishable 503 observations, so the current classifier cannot reliably identify saturation.

Reports include score components, underlying span references, relevant chunk IDs, contrary observations and limitations. Healthy requests in the same interval may indicate an intermittent fault. Temporal ordering and reachability can support an interpretation, but cannot establish causality. Scores are not calibrated probabilities. In the investigation, topology can add a bounded ranking contribution to existing hypotheses. The independent verification step still requires direct and corroborating operational evidence. The report includes the topology candidates even when the verified diagnosis is unknown.

The tool is scoped to the incident time and permitted services. Reads use bounded results and read-only transactions, and the existing LangGraph budgets apply. The endpoint uses the existing telemetry API authorization. Ground truth is restricted to the evaluation harness outside the backend container.

NetworkX interview concepts include directed adjacency, ancestor reachability, strongly connected components, and the distinction between trace correlation and causal attribution. See the [NetworkX DiGraph documentation](https://networkx.org/documentation/stable/reference/classes/digraph.html).

## Run and verify

From the repository root:

```powershell
uv sync --locked --project backend --group knowledge
docker compose up --build --wait api investigation-worker worker
$base = 'http://127.0.0.1:8000/api/v1'
$incidents = Invoke-RestMethod "$base/incidents"
$incidentId = $incidents[0].id
Invoke-RestMethod "$base/incidents/$incidentId/topology" | ConvertTo-Json -Depth 12
```

If no incident exists, follow the [investigation guide](investigation.md) to generate and ingest a timeout incident and run inference. Supply the existing bearer token if configured. Inspect nodes, edges, candidate components and references. Start the investigation as usual and inspect its report's topology_candidates field.

## Evaluation

Run the existing ML pipeline first if the model artifact is missing. The evaluation searches for a compatible full generated dataset and invokes the scenario generator if one is absent. The quick evaluation uses the final chronological test seed, and full uses both held-out seed groups. It uses entire episode telemetry and derives anomaly timestamps using the serving artifact. Episode identity and split membership are used for grouping; fault type and target labels are joined in the evaluation process after predictions. No controller timeline selects the input window.

```powershell
$env:PYTHONPATH='backend;.'
$env:RAG_PROVIDER='offline'
& backend/.venv/Scripts/python.exe -m evaluation.topology --mode full
```

Use the existing local Ollama installation for a real LLM-only comparison:

```powershell
$env:RAG_PROVIDER='ollama'
$env:RAG_OLLAMA_URL='http://127.0.0.1:11434'
$env:RAG_OLLAMA_MODEL='qwen2.5:0.5b'
& backend/.venv/Scripts/python.exe -m evaluation.topology --mode quick
```

For Bash use `export PYTHONPATH=backend:.` and `export RAG_PROVIDER=ollama` (and the corresponding URL and model exports), then `uv run --locked --project backend python -m evaluation.topology --mode quick`. The evaluation writes JSON to reports/generated/topology.json by default. Specify --output to preserve separate runs. Offline mode omits the LLM baseline. The LLM receives graph-free per-service telemetry summaries and produces structured ranked candidates. Timeout, invalid output and abstention count as misses. Earliest-anomaly and highest-error baselines rank services only, so their fault-type accuracy is not applicable. Cascade is mapped to its underlying downstream timeout mechanism.

The deterministic score ablation sets the topology weight to zero and renormalizes the other weights. A second ablation replays the actual investigation hypothesis analyzer with the same bounded trace, log and metric evidence with and without topology candidate evidence. This is an analyzer-level replay rather than a complete live LangGraph quality evaluation. Documentation relevance is zero in the exported-data replay because the knowledge database is not attached. The normal REST and investigation paths retrieve runbooks.

## Observed results

Full offline replay of 14 faulty episodes (two additional healthy controls), dataset 037e56fc-d189-44a5-aab9-5d00803e538c and model 20261203T113655-0af1e608e1.

| Strategy | Top-1 | Top-3 | Fault type |
| --- | ---: | ---: | ---: |
| Topology scoring | 10/14 | 12/14 | 8/14 |
| Score without topology | 10/14 | 12/14 | 8/14 |
| Earliest anomaly | 1/14 | 9/14 | N/A |
| Highest error rate | 0/14 | 6/14 | N/A |
| Investigation analyzer with topology | 6/14 | 8/14 | 6/14 |
| Investigation analyzer without topology | 6/14 | 8/14 | 6/14 |

Quick replay using actual local Ollama Qwen 2.5 0.5B on the final held-out seed (seven faults, one healthy control):

| Strategy | Top-1 | Top-3 | Fault type |
| --- | ---: | ---: | ---: |
| Topology scoring | 5/7 | 6/7 | 4/7 |
| Score without topology | 5/7 | 6/7 | 4/7 |
| Earliest anomaly | 1/7 | 5/7 | N/A |
| Highest error rate | 0/7 | 3/7 | N/A |
| Investigation analyzer with topology | 3/7 | 4/7 | 3/7 |
| Investigation analyzer without topology | 3/7 | 4/7 | 3/7 |
| LLM-only (Qwen) | 0/7 | 7/7 | 1/7 |

The ablation did not improve aggregate accuracy on this held-out sample. The evidence replay for the original investigation analyzer has much lower localization accuracy than the aggregate candidate scoring. The limited three-service graph makes top-3 relatively easy. These are episode-level retrospective quality measurements, and further work is needed to establish live incident localization quality.

Run tests with `uv run --locked --project backend pytest -c backend/pyproject.toml`. For PostgreSQL topology and investigation integration tests, first run the Compose database, Redis and migrations, set RESOLVEAI_RUN_INVESTIGATION_INTEGRATION=1, and run `uv run --locked --project backend pytest -c backend/pyproject.toml tests/test_investigation_integration.py` from the repository root.

Local backend regression and integration suite passed 85 tests with six testbed or frontend smoke checks skipped. The locked Python 3.12 API image built and readiness reported PostgreSQL and Redis up. A fresh timeout episode (seed 347) generated 24 requests, 72 logs, 184 spans, and nine metric intervals. Ingestion inserted 340 records with zero rejections. Inference scored 54 windows and detected 35 anomalies grouped into one incident. The live REST graph returned gateway to order and order to payment with 24 observed links each. Payment ranked first with score 0.725 and downstream_timeout. The persisted offline LangGraph investigation completed with a supported payment downstream_timeout diagnosis.

Keep .env, model caches, artifacts/models, data/generated and reports/generated out of Git.
