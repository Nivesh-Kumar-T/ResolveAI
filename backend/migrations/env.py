from alembic import context
from sqlalchemy import create_engine, pool

from app import incident_models, investigation_models, knowledge_models, ml_models, security_models, telemetry_models, testbed_schema
from app.settings import Settings

url = Settings().database_url
target_metadata = telemetry_models.Base.metadata  # Testbed and detector tables register here too.

if context.is_offline_mode():
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
