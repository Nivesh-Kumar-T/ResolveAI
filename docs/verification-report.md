# Final engineering verification report

**Review date:** 2026-12-22 (Asia/Kolkata)

**Scope:** local checkout, Docker Compose application, testbed, telemetry ingestion, quick CPU training, model loading, frontend production image and desktop/mobile browser layout.

**External deployment:** none.

## Passed checks

| Check | Observed result |
| --- | --- |
| Compose deployment smoke | 4 passed, 2 skipped, 118 deselected in the initial smoke selection. |
| Full backend suite with the same opt-in variables used by CI | 120 passed, 4 skipped in 24.44 s. Skips were the generated-benchmark and testbed-context tests run separately below. |
| Private testbed integration | 2 passed, 122 deselected in 12.41 s. |
| Telemetry integration | 1 passed, 123 deselected in 16.32 s. |
| Frontend browser layout | Playwright desktop and mobile projects: 2 passed in 12.4 s, including navigation, responsive overflow checks, overview/topology and theme rendering. |
| Python lint and scoped type check | Ruff reported all checks passed; `ty` reported all checks passed. |
| Frontend lint and type check | `npm run lint` and `npm run typecheck` both exited successfully. |
| Frontend production build | Host `npm run build` completed; a fresh uncached Docker build with pinned Node 24.23.0 also compiled, type-checked and emitted the production image. |
| Bootstrap | `python scripts/bootstrap.py` exited successfully, migrated PostgreSQL, verified dependencies, started the local API/frontend/workers, and passed readiness. |
| Knowledge initialization | Pinned BGE embedding and cross-encoder weights loaded; four bundled documents indexed as ready. |
| Quick scenario generation and ingestion | Dataset `2e71a2d4-a671-4954-8f55-5ba8fe57f4e6`: 15 episodes, 360 requests, 1,044 logs, 2,688 spans, 135 metric intervals; 4,986 telemetry rows inserted, zero duplicate and rejected rows. |
| Quick ML training | Trained and evaluated version `20261222T041551-b1a422afec` from the generated dataset using 172/178/178 train/validation/test windows. Verification returned status `verified`. |
| Model serving | `/api/v1/detector/status` returned ready with the new version. Inference task executed against the freshly ingested traffic; a query observed 180 saved anomaly rows after the scheduler processed that telemetry. A subsequent one-off replay was up to date and returned zero new windows. |
| Saved benchmark data | The older saved 108-episode offline benchmark was inspected and its exact run ID and metrics are recorded in the README and [evaluation guide](evaluation.md). |
| Migration drift and docs | `alembic check` reported no new upgrade operations; relative Markdown links resolved and portfolio Markdown had no trailing whitespace. |

The local Compose application was stopped after browser verification and artifact collection using the cleanup command below. Persistent named volumes are retained.

## Failed checks

- The locked Python vulnerability audit fails on `Pillow 13.0.0`, advisory `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`. Its output states that no fixed version is available. This is an unresolved dependency finding, not a test failure. The Node audit passed in the corresponding GitHub Actions run.

## Corrected command invocations

- A first Playwright command form was parsed by PowerShell as test paths; the direct `npx playwright test --grep 'desktop and mobile pages'` command selected and passed both desktop and mobile tests.
- Early container test/lint commands used host-relative paths from `/workspace/backend`. The corrected commands used container-relative paths and passed. The first `ty` command also needed the CI `PYTHONPATH`; it passed after setting it.
- The first trainer invocation omitted the Compose `testbed` profile required by a declared service dependency. Rerunning with `--profile testbed --profile tools` completed training successfully.

## Unverified or partially verified

- The full 108-episode benchmark was not regenerated during this final review. Its saved outputs are from the explicitly identified previous run, not a new run.
- The quick run verified code paths and produced metrics, but its five-episode test partition has only 178 windows and five incident groups. Isolation Forest scored precision 0.518, recall 0.915, F1 0.662 and average precision 0.513 at window level. Its incident false-alert rate is unstable over only 0.00248 healthy observed hours. Do not treat this quick metric as a production-quality estimate.
- The final browser tests covered page rendering, responsiveness and theme. Authenticated end-to-end review, document upload, live demo scenario and streamed LLM flows require the gated credentials/test configuration and were not all repeated here.
- The local Qwen provider and cloud providers were not run as part of this final verification. The core tests used deterministic offline behavior; no cloud calls or billing occurred.
- The Compose service output warned about legacy orphan containers `resolveai-checkout-1` and `resolveai-inventory-1` from an earlier service layout. They are stopped. Remove them with `docker compose --profile '*' down --remove-orphans` if desired; this leaves named database/cache volumes in place.
- A running public deployment, VM, DNS, TLS certificate and GitHub Actions follow-up run were not created or changed by this review.

## Measured benchmark results

The full benchmark results remain tied to run `20261221T120713-5db29a4d` and 108 generated episodes. The README reports its detector, retrieval, diagnosis and ablation values. The evaluator's known limitations include provisional retrieval labels, deterministic rather than semantic support scoring, a short healthy exposure, three services and structured fixture attacks. Provider-dependent offline comparison methods remain unavailable instead of receiving mock scores.

The 22 December quick run is recorded separately in the ignored local artifact directory `artifacts/training/20261222T041551-b1a422afec/`. Its tiny healthy exposure creates extreme false-alert-per-hour rates for some detectors; the report does not promote those rates as stable estimates.

## Resource requirements

The quick validation ran locally with Docker Desktop on CPU. The existing deployment guide gives a planning target of roughly 4 vCPU, 8 GB RAM and 40 GB disk for a small VM, including model images and caches. First initialization downloads pretrained encoder/reranker weights and needs network access and additional disk space. Actual resources vary with model cache state, testbed load and benchmark size. No GPU, manual external dataset, notebook or Colab was needed.

## Deployment status and remaining operator steps

- Local Docker bootstrap and application readiness: passed.
- Public or private external deployment: not performed.
- Before public use: create a dedicated sanitized deployment, provision unique secrets and a viewer account, set the public overlays, configure HTTPS/DNS and edge rate limits, back up data, and review the outstanding Pillow audit finding.
- Before presenting the saved full benchmark as a current release result: regenerate or explicitly present its original date/run ID and preserve the current quick smoke metrics as separate evidence.
- Human review should assess provisional retrieval questions, citations and diagnosis quality before using the benchmark for a portfolio claim.

## Commands used

The main verified commands were:

```powershell
docker compose --profile test run --build --rm smoke
docker compose --profile test run --rm -e RESOLVEAI_RUN_INTEGRATION=1 -e RESOLVEAI_RUN_ML_INTEGRATION=1 -e RESOLVEAI_RUN_KNOWLEDGE_INTEGRATION=1 -e RESOLVEAI_RUN_RAG_INTEGRATION=1 -e RESOLVEAI_RUN_INVESTIGATION_INTEGRATION=1 -e RESOLVEAI_RUN_INCIDENT_INTEGRATION=1 -e RESOLVEAI_RUN_SECURITY_INTEGRATION=1 smoke pytest -c pyproject.toml ../tests -q -rs
docker compose --profile testbed run --build --rm testbed-check
docker compose --profile testbed run --build --rm telemetry-check
npx playwright test --grep 'desktop and mobile pages' # from frontend/
python scripts/bootstrap.py
docker compose --profile testbed run --build --rm scenario --mode quick --scenarios healthy database timeout latency cascade --requests 8 --phase-seconds 1 --seed 42 --seed 73 --seed 101 --ingest
docker compose --profile testbed --profile tools run --rm trainer python -m ml.pipeline --mode quick
docker compose --profile testbed --profile tools run --rm trainer python -m ml.pipeline --stage verify
docker compose build --no-cache frontend
docker compose exec -T api alembic check
```

From `frontend/`, the host commands `npm run lint`, `npm run typecheck` and `npm run build` also exited successfully.

## Files created or updated

- Updated: `README.md`, `docs/roadmap.md`.
- Added: `CONTRIBUTING.md`, `docs/api.md`, `docs/model-card.md`, `docs/dataset-card.md`, `docs/demo-script.md`, `docs/interview-prep.md`, `docs/verification-report.md`, and `docs/adr/` decision records.
- Added actual app screenshots: `docs/screenshots/overview-desktop.png`, `topology-desktop.png`, `overview-mobile.png`, `topology-mobile.png`.
- No source-code, dependency or migration files were changed during this final documentation review.

To stop services and remove only containers/networks while retaining database and model-cache volumes:

```powershell
docker compose --profile '*' down --remove-orphans
```
