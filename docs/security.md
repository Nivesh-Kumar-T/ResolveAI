# Security and reliability

Module 12 adds account sessions, API authorization and bounded requests. Development retains the existing local token workflow unless `AUTH_REQUIRED=true`. Production always requires account authentication. Create accounts locally after applying migrations. There are no default credentials.

```powershell
docker compose up -d db redis
docker compose run --rm migrate
docker compose run --rm api python -m app.security_cli alice --role admin
```

Set `AUTH_REQUIRED=true` in the ignored `.env`, configure `AUTH_ORIGINS` with the exact dashboard origin, and restart the API and frontend. For production use HTTPS, `APP_ENV=production`, a unique database password of at least 16 characters and `SESSION_SECURE_COOKIE=true`. Use a secret manager or protected deployment environment. Provision named accounts with the same CLI; changing or disabling an account invalidates prior sessions. The browser login uses an opaque Redis-backed session, with only a hash of each session token used as its Redis key. Cookies are HttpOnly and SameSite Strict, with Secure enforced in production. Passwords are salted scrypt hashes (N=32768, r=8, p=3), and concurrent hashing is bounded. Logout removes the Redis session.

| Role | Permissions |
| --- | --- |
| viewer | Read dashboard, telemetry, knowledge and RAG |
| operator | Viewer access plus investigation and knowledge mutations |
| reviewer | Viewer access plus authorized incident report and human review operations |
| admin | All account roles' capabilities |

Collector tokens have ingestion-only scope in strict mode. Review authorization is checked again at incident endpoints. Browser mutations require an approved Origin. Read-only dashboard mode is enforced at the API as well as the proxy. The testbed checks deployment environment before installing fault routes, and its internal services are isolated in Compose. Do not publish the testbed or database/Redis ports in a production deployment.

Redis fixed-window limits cover API, login IP/account and LLM requests. Redis failures deny protected operations; liveness and readiness remain available. Production deployment behind a proxy needs an additional per-client edge limiter because the API deliberately ignores arbitrary forwarded IP headers. Audit events are persisted for strict-mode authenticated and rejected actions, with a database trigger preventing modification/deletion/truncation of audit rows. Database owners can change the schema; use independent audit retention and least-privilege database roles for a real production deployment.

Request bodies, upload sizes, concurrent buffers and PDF extraction limits are enforced. Supported documents undergo extension, signature/encoding and parsing checks. Files cannot select local paths, run PDF scripts or launch external PDF decoders. PDF extraction rejects catalog actions, embedded files and scripts. It does not provide malware scanning or process-level parser isolation. Add those controls for public untrusted uploads. SQLAlchemy uses bound parameters and validates query filters. Provider destinations are administrator-configured and host-allowlisted, with HTTPS and public IP checks for cloud LLMs, no redirects and no environment proxies. DNS resolution and connection are separate operations; enforce an egress firewall to mitigate DNS rebinding and restrict deployment destinations.

Telemetry and knowledge excerpts undergo secret redaction. The RAG and investigation paths treat retrieved text as untrusted, filter recognizable instruction override attempts and validate citation identifiers against actual source records. The heuristic is not a comprehensive detector for adversarial text. Tool calls remain scoped, typed, read-only and bounded independently of model output. Ground-truth data and fault controls remain outside agent tools. Human review cannot run arbitrary commands.

References: [OWASP password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html), [session management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html), [SSRF prevention](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html), [file upload](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html), [pypdf security configuration](https://pypdf.readthedocs.io/en/7.4.2/user/security.html).
