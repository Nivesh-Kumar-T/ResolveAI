# ADR 0001: Local-first Compose deployment

- **Status:** Accepted
- **Context:** The project must be reproducible on a student workstation without buying cloud infrastructure, and should work on Windows as well as Linux.
- **Decision:** Run PostgreSQL, Redis, API, workers, frontend and optional testbed/observability services using Docker Compose profiles. Provide a cross-platform Python bootstrap and PowerShell convenience commands.
- **Consequences:** Service topology and health checks can be reviewed in source and run locally. Persistent volumes survive container restarts. First build and pretrained-model initialization need network access and disk. Compose is not a substitute for production secrets, backups, TLS or host hardening.
