# Deployment and initialization

ResolveAI runs on Docker Compose with Python 3.12 backend images and Node 24 standalone frontend output. The API and Celery workers share runtime stages, the knowledge image adds pinned CPU model libraries, and the offline training image adds scikit-learn and plotting. Application containers run without root privileges. PostgreSQL, Redis and Prometheus use their upstream images. Long-running services restart unless explicitly stopped; migration, training and initialization jobs exit when finished.

## Windows quick start

Install Python 3.12+ and Docker Desktop with Compose 2.24.4 or newer, start Docker Desktop, and run the following from the repository root in PowerShell. No host `uv`, Node, notebook, model download command or external account is needed for the bootstrap.

```powershell
python --version
docker version
docker compose version
python scripts/bootstrap.py
```

On systems where Python is installed through the Windows launcher, use `py -3.12 scripts/bootstrap.py` instead. Bootstrap creates `.env` only when it is absent, generates random database, collector and demo credentials without printing them, verifies services, migrates the schema, checks the configured ML bundle, reuses or generates actual quick training episodes and trains only when a compatible default bundle is missing. It then initializes the bundled runbooks and pinned embedding/reranking weights, starts the API, frontend, workers and scheduler, and checks readiness. Explicitly configured missing model versions cause initialization to fail so they cannot silently select a different model. The first uncached build and dataset training can take several minutes; subsequent runs reuse local images, weights and compatible artifacts. Existing `.env` settings are preserved.

Open `http://localhost:3000`. If bootstrap generated `.env`, enter its `TELEMETRY_API_TOKEN` in the dashboard's **Credentials → Telemetry / knowledge token** field. Keep this token private. If you enabled strict account authentication, provision an account using the security guide and sign in instead. For the local testbed and observability stack, set `DEMO_ENABLED=true` in `.env`, then run:

```powershell
python scripts/bootstrap.py --full
docker compose --profile local --profile testbed --profile demo ps
```

Use the configured demo token from your private `.env` in the local dashboard credentials dialog. The `local` profile enables the knowledge worker and inference scheduler. The `testbed` profile enables the private order/payment/gateway, Prometheus and collector. The `demo` profile adds the optional controller. Run one-shot scenario, telemetry import and test commands explicitly; they belong to the `tools` profile. The bootstrap starts only its intended services. To stop the project while retaining state:

```powershell
docker compose --profile '*' down
```

For a faster restart after initialization:

```powershell
docker compose --profile local up -d --wait
```

The full local stack can be started after bootstrap with `docker compose --profile local --profile testbed --profile demo up -d --wait`. Avoid enabling the `tools` profile with an untargeted `up` because it contains one-shot administrative jobs.

## Data and model persistence

Named volumes keep PostgreSQL data, Redis AOF data, Prometheus history and the shared Hugging Face cache. The serving model directory is `artifacts/models/`, mounted read-only by inference services. Training outputs and datasets stay on the host. Only the explicitly invoked offline training container and local scenario controller mount the training labels; API, frontend and investigation workers have no ground-truth mount. Bootstrap accepts `--storage-root <directory>` for a separate artifact and dataset workspace and `--project-name <name>` for separate Compose resources. On Linux it uses the invoking user's UID/GID for bind-mount writers. If running scenario/training commands manually on Linux, set `RESOLVEAI_UID=$(id -u)` and `RESOLVEAI_GID=$(id -g)` in the shell environment (use `export` for both). New model caches use the image's non-root user. Preserve the existing project's named volumes when upgrading.

After the pretrained cache has been populated, set `HF_HUB_OFFLINE=1` to require local cached weights and avoid network lookups during initialization and inference.

## Schema updates

From a deployment with an existing backup, run:

```powershell
docker compose --profile local stop api frontend worker investigation-worker knowledge-worker beat
docker compose up -d --wait db redis
docker compose run --build --rm migrate
docker compose --profile local up -d --build --wait
```

Use the same overlay files and project name as the normal deployment. Alembic tracks revisions in PostgreSQL. Do not edit historical migrations or delete volumes for a routine upgrade.

## Linux VM and HTTPS

For a small CPU demo, plan for an x86-64 Linux VM with approximately 4 vCPU, 8 GB RAM and 40 GB disk to accommodate model images and caches. The full testbed or local Ollama may need more capacity. Actual resource needs depend on model and workload. The VM, DNS name, Docker Engine/Compose, Python 3.12+ and Caddy must be provisioned separately. Use the official [Docker Engine installation guide](https://docs.docker.com/engine/install/) for your Linux distribution and [Caddy installation guide](https://caddyserver.com/docs/install). No VM or domain was purchased or deployed during Module 13.

Copy the repository to the VM yourself. Initialize configuration on the VM from `.env.example` or copy your securely stored deployment configuration. Set unique credentials and use a dedicated demo database containing only reviewed, non-sensitive telemetry and documents. Prepare a compatible `artifacts/models/` locally first and transfer it securely; alternatively transfer a compatible training dataset into the private offline training workspace. Fault-based generation is blocked in production and read-only mode. Protect `.env` with `chmod 600 .env`. Set the following values in `.env`, with your own hostname and passwords:

```dotenv
APP_ENV=production
AUTH_REQUIRED=true
SESSION_SECURE_COOKIE=true
AUTH_ORIGINS=["https://resolveai.example.com"]
POSTGRES_PASSWORD=<unique-long-random-password>
TELEMETRY_API_TOKEN=<unique-random-collector-token>
DEMO_ENABLED=false
INVESTIGATION_AUTO_TRIGGER=false
LLMOPS_EXPORT_ENABLED=false
RAG_PROVIDER=offline
```

Run `python3 scripts/bootstrap.py --production` (private authenticated deployment) or `python3 scripts/bootstrap.py --public` (shared read-only viewer deployment). If a config file is absent, bootstrap generates safe local secrets but the production domain and Secure cookie settings still need to be configured by the operator. Production overlay removes all host database, Redis and API port mappings. Only the dashboard is bound to loopback. Public overlay additionally enforces read-only API and frontend settings, disables demo controls and real-provider calls, and disables automatic investigations. The testbed route registration is disabled even if someone manually selects its profile in production. There are no external remediation execution routes.

Provision an account via a local administrator session. For public viewing, only provision a viewer account to share with visitors. Use a dedicated sanitized demo instance. Production requires a session for protected data and never provides a default or anonymous admin account.

```bash
docker compose -f compose.yaml -f compose.production.yaml -f compose.public.yaml run --rm api python -m app.security_cli demo-viewer --role viewer
```

For a private deployment omit `-f compose.public.yaml` and provision an admin with `--role admin`. Use Caddy on the host to proxy the loopback frontend. Copy `infra/Caddyfile.example` to the host Caddy configuration, replace `resolveai.example.com`, point DNS at the VM, and allow inbound TCP 80 and 443 (plus restricted SSH). Do not open database, Redis or testbed ports in the firewall. On a typical system package installation:

```bash
sudo cp infra/Caddyfile.example /etc/caddy/Caddyfile
sudoedit /etc/caddy/Caddyfile
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
```

Caddy obtains and renews certificates when DNS and network prerequisites are met. The reverse proxy flushes streaming responses without buffering. Configure edge rate limiting for a public domain; the backend's limiter sees the proxy address. Verify TLS and login via the HTTPS hostname. See [Caddy automatic HTTPS](https://caddyserver.com/docs/automatic-https). Keep production behind HTTPS, use separate database roles and restrict network egress as described in [security.md](security.md).

Restart and stop a public deployment with its same overlays:

```bash
docker compose -f compose.yaml -f compose.production.yaml -f compose.public.yaml --profile local up -d --wait
docker compose -f compose.yaml -f compose.production.yaml -f compose.public.yaml --profile '*' down
```

Ollama is optional. The local Docker default uses `host.docker.internal`; on Linux provision an approved reachable Ollama endpoint and set `RAG_OLLAMA_URL`, `RAG_OLLAMA_ALLOWED_HOSTS` and `RAG_OLLAMA_MODEL` explicitly. No cloud key is required for local offline testing or Ollama. The public overlay deliberately forces offline software-test answers.

## Backups and restoration

Back up PostgreSQL and the serving artifacts regularly; encrypt and store backups outside the VM. Do not commit backups. Stop writers for a coordinated snapshot. The following PowerShell commands avoid binary stdout redirection (which can corrupt dump files in older PowerShell). Apply the same Compose `-f` and `-p` options to every command if using overlays or a named project.

```powershell
New-Item -ItemType Directory -Force .local/backups
docker compose --profile local stop api frontend worker investigation-worker knowledge-worker beat
docker compose exec -T db sh -c 'pg_dump --format=custom --no-owner -U "$POSTGRES_USER" "$POSTGRES_DB" -f /tmp/resolveai.dump'
docker compose cp db:/tmp/resolveai.dump .local/backups/resolveai.dump
docker compose exec -T db rm /tmp/resolveai.dump
Copy-Item -Recurse artifacts/models .local/backups/models
docker compose --profile local up -d --wait
```

On Bash use `mkdir -p .local/backups` and `cp -a artifacts/models .local/backups/models`; the Docker commands are identical. Save `.env` independently in encrypted storage. Redis AOF persists normal restarts. For disaster recovery, prefer a fresh Redis instance to avoid resurrecting old authentication sessions; durable investigations and queued knowledge versions can be resumed through existing APIs. If a cold Redis backup is necessary for broker continuity, stop every writer and Redis, then `docker compose cp redis:/data .local/backups/redis-data`. Treat this archive as credential-bearing state and restore only in an isolated recovery environment before reconnecting clients.

Restore into an empty, separate database deployment with no backend/worker started. For example, configure non-conflicting ports in the private restore environment and use a separate Compose project name:

```powershell
$env:POSTGRES_PORT = '15432'
$env:REDIS_PORT = '16379'
$env:API_PORT = '18000'
$env:FRONTEND_PORT = '13000'
docker compose -p resolveai-restore up -d --wait db redis
docker compose -p resolveai-restore cp .local/backups/resolveai.dump db:/tmp/resolveai.dump
docker compose -p resolveai-restore exec -T db sh -c 'pg_restore --exit-on-error --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/resolveai.dump'
docker compose -p resolveai-restore run --rm migrate
New-Item -ItemType Directory -Force .local/restore-workspace/artifacts
Copy-Item -Recurse .local/backups/models .local/restore-workspace/artifacts/models
python scripts/bootstrap.py --project-name resolveai-restore --storage-root .local/restore-workspace
```

The `resolveai-restore` project must be new and the target artifact directory empty beforehand. For Bash, use `export POSTGRES_PORT=15432 REDIS_PORT=16379 API_PORT=18000 FRONTEND_PORT=13000`, `mkdir -p .local/restore-workspace/artifacts` and `cp -a .local/backups/models .local/restore-workspace/artifacts/models`; the remaining Docker and Python commands are identical. Bootstrap verifies the restored model before starting inference and rebuilds the pretrained cache from pinned revisions when necessary. Validate data, model version, readiness and account access in the restored project before switching traffic. Restoration commands assume a new database; restoring over the live database requires a separate maintenance procedure. If restoring a cold Redis archive for a recovery experiment, use a separate new project, `docker compose -p resolveai-redis-restore create redis`, `docker compose -p resolveai-redis-restore cp .local/backups/redis-data/. redis:/data`, and `docker compose -p resolveai-redis-restore start redis`. This optional cold-archive procedure has not been exercised locally.

## Local acceptance checks

On December 21–22, 2026, the isolated Windows Compose project completed bootstrap with an existing compatible serving bundle, then with missing artifacts in a separate storage workspace. The fresh run produced 15 real scenario episodes containing 360 requests, 1,044 logs, 2,688 traces and 135 metric intervals; training produced a verified CPU serving bundle. A later bootstrap with cached pretrained files and the existing bundle reused both and found four knowledge documents already indexed. The full testbed and observability stack passed readiness checks, including the Collector's HTTP health endpoint. Redis retained an explicitly created fixture key across restart. A PostgreSQL dump restored into a new database with migration `0009_security` and all four knowledge documents.

The backend host run passed 118 tests and skipped six tests that require an active Compose deployment; the subsequent Linux-container API/frontend smoke suite passed four tests (including one repeated DB integration), the private testbed suite passed two and the real telemetry test passed one. Desktop and mobile browser layout tests passed. After the final Transformers upgrade, the rebuilt Linux-container backend suite passed 117 tests, with one optional generated-benchmark test skipped and six separate deployment smoke/testbed tests deselected. The final API image using Transformers 5.25.0 returned three real results from a hybrid reranked retrieval request and resolved its first citation. In the actual production/public overlay, the API, database and Redis lacked host port mappings; unauthenticated reads returned 401, viewer login and reading four documents succeeded, and mutation, fault injection and recovery returned 403. A direct backend administrator mutation also returned 403, and a separately instantiated production gateway had no fault injection routes. External HTTPS DNS/certificate provisioning and hosted CI runs have not been executed. See [CI notes](ci.md) for the current dependency audit finding.
