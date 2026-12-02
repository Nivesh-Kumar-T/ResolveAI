from alembic import context
from sqlalchemy import create_engine, pool

from app import testbed_schema
from app.settings import Settings

url = Settings().database_url

if context.is_offline_mode():
    context.configure(url=url, target_metadata=testbed_schema.Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=testbed_schema.Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
