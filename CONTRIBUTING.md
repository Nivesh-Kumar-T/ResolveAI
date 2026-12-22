# Contributing to ResolveAI

ResolveAI is a learning and portfolio project. Contributions should keep its evidence boundary, local fault isolation and reproducible offline path intact.

## Before changing code

1. Read [AGENTS.md](AGENTS.md), the relevant module guide and the [architecture](docs/architecture.md).
2. Check `git status` and `git diff` so you know whether the working tree already contains changes.
3. Install the project runtimes listed in the README. Use `uv sync --locked --project backend` for the Python environment and `npm ci` in `frontend` for the exact Node dependency lock.
4. Never add `.env`, generated telemetry, private labels, model weights, caches, database volumes or raw evaluation outputs.

## Engineering expectations

- Keep API request and response types explicit and update the OpenAPI-facing models when a contract changes.
- Write migrations for schema changes, commit migration files, and test both clean and existing-database upgrades.
- Use deterministic offline LLM behavior in software tests. Tests must not make paid cloud calls.
- Keep controller metadata and evaluation labels outside all inference and agent mounts.
- Treat telemetry, retrieved documents, LLM responses and tool outputs as untrusted input.
- Give investigation tools fixed, validated read-only operations. Human approval must not execute external remediation.
- Use stable IDs and idempotent operations for telemetry, knowledge versions, jobs and incident reviews.
- Explain any measured performance change with the command, sample and environment used.

## Local verification

For the fast host checks, run `uv run --locked --project backend pytest -c backend/pyproject.toml tests -q`. Run the integration profile described in [deployment](docs/deployment.md) when Docker is available. In `frontend`, run `npm ci`, `npm run lint`, `npm run typecheck`, `npm run build` and the relevant Playwright tests. Avoid running real-provider benchmarks unless you configure explicit token and cost caps.

## Change review

Inspect `git diff` before staging. Stage named files rather than whole generated directories, then inspect `git diff --cached`. Use a conventional commit such as `fix: ...`, `feat: ...`, `docs: ...` or `test: ...`. The repository owner performs every Git state change and remote operation.

## Reporting a change

Include the intent, files changed, exact commands run, actual results, known limitations and whether Docker, model downloads or external provider calls were involved. If a test was not run, say why instead of describing its expected outcome as a result.
