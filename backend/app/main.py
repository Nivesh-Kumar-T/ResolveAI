from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from app import api, dashboard_api, health, incident_api, investigation_api, knowledge_api, ml_api, rag_api, telemetry_api, topology_api
from app.database import build_engine
from app.observability import configure_http, configure_logging, logger
from app.settings import Settings
from app.rag_retrieval import Retriever
from app.security import router as security_router
from ml.artifacts import ArtifactError, Registry


def create_app(settings: Settings | None = None) -> FastAPI:
    configuration = settings if settings is not None else Settings()
    configure_logging(configuration.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = build_engine(configuration)
        app.state.retriever = Retriever(app.state.engine, configuration)
        try:
            try:
                app.state.detector.get()
            except ArtifactError as error:
                logger.info("ml_artifact", extra={"fields": {"status": error.status}})
            with Redis.from_url(
                str(configuration.redis_url),
                socket_connect_timeout=2,
                socket_timeout=2,
                retry=Retry(NoBackoff(), 0),
            ) as redis, health.readiness_probes(app.state.engine, redis) as probes:
                app.state.redis = redis
                app.state.probes = probes
                yield
        finally:
            app.state.engine.dispose()

    production = configuration.app_env == "production"
    app = FastAPI(title="ResolveAI API", version="0.1.0", lifespan=lifespan,
                  docs_url=None if production else "/docs", redoc_url=None if production else "/redoc",
                  openapi_url=None if production else "/openapi.json")
    app.state.settings = configuration
    app.state.detector = Registry(configuration.ml_artifact_root, configuration.ml_model_version)
    configure_http(app)
    app.include_router(health.router, prefix="/health")
    app.include_router(api.router)
    app.include_router(security_router)
    app.include_router(telemetry_api.router)
    app.include_router(telemetry_api.otlp)
    app.include_router(ml_api.router)
    app.include_router(knowledge_api.router)
    app.include_router(rag_api.router)
    app.include_router(investigation_api.router)
    app.include_router(topology_api.router)
    app.include_router(incident_api.router)
    app.include_router(dashboard_api.router)
    return app
