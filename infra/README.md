# Development infrastructure

Run Docker Compose commands from the repository root. The Compose file and Dockerfiles live beside the source used to build them. The `test` profile adds integration and smoke tests. The `testbed` profile adds a separate PostgreSQL instance, three instrumented services, Prometheus and the dataset runner. Use the explicit service targets in the [testbed guide](../docs/testbed.md) to start it.

## Configuration

Copy `.env.example` to the ignored root `.env`. The example password is a local placeholder. Use your own values for shared environments. Default published ports bind to the host loopback interface.

| Setting | Effect |
| --- | --- |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Database identity shared by PostgreSQL and the backend. PostgreSQL uses these values to initialize a new volume. Changing the file later does not alter database roles on an existing volume. |
| `POSTGRES_PORT`, `REDIS_PORT` | Host ports. Containers use PostgreSQL on port 5432 and Redis on port 6379 through the Compose network. |
| `API_PORT`, `FRONTEND_PORT` | Published HTTP ports for Compose. For native dev servers, set the equivalent CLI port explicitly. |
| `POSTGRES_HOST`, `REDIS_URL` | Native API connection overrides. If changing the Redis host port, set `REDIS_URL=redis://127.0.0.1:<port>/0` in root `.env`. |
| `API_BASE_URL` | Server-side frontend origin for the FastAPI connection. Compose sets it internally. For native dev, export it or set it in `frontend/.env.local` if the API is on a different port. |
| `APP_ENV`, `LOG_LEVEL` | API environment and request logger verbosity. |

This stack is for local development. The PostgreSQL data lives in a named volume. Redis has no durable result storage configured. The application uses Redis as the Celery broker, with future durable job records owned by PostgreSQL.

## Verification and troubleshooting

```powershell
docker compose --profile test --profile testbed config --quiet
docker compose ps -a
docker compose logs api migrate worker
docker compose --profile test run --build --rm smoke
```

For a host-side integration test, start `db` and `redis`, run the upgrade as in the README, then run the following from `backend`.

```powershell
$env:RESOLVEAI_RUN_INTEGRATION = '1'
uv run --locked pytest -m integration
Remove-Item Env:RESOLVEAI_RUN_INTEGRATION
```

In Bash use `RESOLVEAI_RUN_INTEGRATION=1 uv run --locked pytest -m integration`.

To confirm the dashboard reacts to dependency failure, open **System health**, stop Redis with `docker compose stop redis`, and select **Refresh status**. Redis and API readiness should show **Unavailable**, while PostgreSQL remains **Connected**. Restore Redis with `docker compose start redis` and refresh again.

## Git basics in this module

- `.gitignore` keeps untracked local files such as `.env`, dependency directories and artifacts out of ordinary staging. `.dockerignore` keeps generated files and secrets out of Docker build contexts.
- `backend/uv.lock` and `frontend/package-lock.json` pin the resolved dependency tree. Commit both so other machines can use `uv sync --locked` and `npm ci`.
- Environment variables keep local settings and credentials outside the source. Commit the example template with placeholders.
- Review `git status` and `git diff` before staging. Inspect new files directly because `git diff` omits untracked files. After staging, review `git diff --cached` to see exactly what the next commit will contain.
