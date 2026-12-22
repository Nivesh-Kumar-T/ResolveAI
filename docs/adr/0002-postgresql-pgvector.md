# ADR 0002: PostgreSQL for application and vector storage

- **Status:** Accepted
- **Context:** ResolveAI needs transactional incident/audit data, typed telemetry, full-text search and document embeddings with one manageable local database.
- **Decision:** Use PostgreSQL with pgvector and SQLAlchemy/Alembic. Store logs, metrics, spans, knowledge versions, investigations and reviews in appropriate relational models; add indexes for time/service, correlation and text/vector access.
- **Consequences:** Migrations and transactions provide one operational source of truth. Local setup is simple and vector plus keyword retrieval can filter against document metadata. Large telemetry retention and high-volume approximate vector search need further sizing and measurement.
