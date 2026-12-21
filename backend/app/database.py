from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import DeclarativeBase

from app.settings import Settings


class Base(DeclarativeBase):
    pass


def build_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        pool_timeout=2,
        connect_args={"connect_timeout": 2, "options": f"-c statement_timeout={settings.db_statement_timeout_ms} -c lock_timeout=5000"},
    )


def check_database(engine: Engine) -> bool:
    with engine.connect() as connection:
        return connection.execute(text("SELECT '[1,2]'::vector IS NOT NULL")).scalar_one() is True
