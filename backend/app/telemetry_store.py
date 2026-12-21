import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from time import sleep
from typing import TypeVar

from sqlalchemy import Engine, Table, delete, func, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError, OperationalError, TimeoutError

from app import telemetry_models as tables
from app.settings import Settings
from app.telemetry_adapters import Decoded
from app.telemetry_types import Log, Metric, Receipt, Signal, Source, Trace

Value = TypeVar("Value")
SIGNAL_TABLES = {Log: tables.logs, Metric: tables.metrics, Trace: tables.traces}
TRANSIENT_STATES = {"40001", "40P01", "55P03", "57P03"}


class DatabaseUnavailable(Exception):
    pass


def retry_database(operation: Callable[[], Value]) -> Value:
    for attempt in range(3):
        try:
            return operation()
        except (DBAPIError, TimeoutError) as error:
            if isinstance(error, DBAPIError):
                state = getattr(error.orig, "sqlstate", None)
                transient = (
                    error.connection_invalidated or state in TRANSIENT_STATES
                    or (state is not None and state.startswith("08"))
                    or (state is None and isinstance(error, OperationalError))
                )
                if not transient:
                    raise
            if attempt == 2:
                raise DatabaseUnavailable from error
            sleep(0.05 * (2 ** attempt))
    raise AssertionError("Retry attempts exhausted")


def fingerprint(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def row_for(record: Signal) -> dict:
    fields = record.model_dump()
    normalized = record.model_dump(mode="json", exclude={"source"})
    if isinstance(record, Trace):
        identity = [record.trace_id, record.span_id]
    elif isinstance(record, Metric):
        identity = [
            record.service_name, record.metric_name, normalized["timestamp"], record.attributes,
            record.correlation_id,
        ]
    else:
        identity = normalized
    return {"id": fingerprint(identity), **fields}


def ingest(engine: Engine, source: Source, body: bytes, data: Decoded, *, binary: bool = False) -> Receipt:
    batch_id = hashlib.sha256(f"{source}:{binary}\n".encode() + body).hexdigest()
    groups: dict[Table, list[dict]] = {}
    for record in data.records:
        groups.setdefault(SIGNAL_TABLES[type(record)], []).append(row_for(record))
    rejected = [
        {"batch_id": batch_id, "record_number": index, "code": code}
        for index, code in data.errors
    ]

    def persist() -> Receipt:
        with engine.begin() as connection:
            claim = insert(tables.batches).values(id=batch_id, source=source).on_conflict_do_nothing()
            existing = select(tables.batches).where(tables.batches.c.id == batch_id)
            while connection.execute(claim.returning(tables.batches.c.id)).scalar_one_or_none() is None:
                row = connection.execute(existing).mappings().one_or_none()
                if row is not None:
                    return Receipt(batch_id=batch_id, inserted=row["inserted"], duplicates=row["duplicates"],
                                   rejected=row["rejected"], replayed=True)
                # Retention may have removed an expired receipt between these statements.
            inserted = 0
            for table, rows in groups.items():
                statement = insert(table).values(rows).on_conflict_do_nothing().returning(table.c.id)
                inserted += len(connection.execute(statement).all())
            if rejected:
                connection.execute(tables.errors.insert(), rejected)
            counts = {"inserted": inserted, "duplicates": len(data.records) - inserted, "rejected": len(rejected)}
            connection.execute(update(tables.batches).where(tables.batches.c.id == batch_id).values(**counts))
            return Receipt(batch_id=batch_id, **counts)

    return retry_database(persist)


def read_page(engine: Engine, table: Table, filters: dict, limit: int, before=None) -> list[dict]:
    time = table.c.timestamp if "timestamp" in table.c else table.c.received_at
    statement = select(table).order_by(time.desc(), table.c.id.desc()).limit(limit + 1)
    start, end = filters.get("start"), filters.get("end")
    if start is not None:
        statement = statement.where(time >= start)
    if end is not None:
        statement = statement.where(time < end)
    if before is not None:
        statement = statement.where(tuple_(time, table.c.id) < tuple_(*before))
    if table is tables.logs and filters.get("q"):
        statement = statement.where(table.c.message.icontains(filters["q"], autoescape=True))
    for field, value in filters.items():
        if field in table.c and value is not None:
            statement = statement.where(table.c[field] == value)
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(statement).mappings()]


def statistics(engine: Engine, start: datetime) -> list[dict]:
    table = tables.batches
    statement = select(
        table.c.source, func.count().label("batches"), func.sum(table.c.inserted).label("inserted"),
        func.sum(table.c.duplicates).label("duplicates"), func.sum(table.c.rejected).label("rejected"),
    ).where(table.c.received_at >= start).group_by(table.c.source).order_by(table.c.source)
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(statement).mappings()]


def prune(engine: Engine, settings: Settings, *, chunk_size: int = 1000, max_chunks: int = 100) -> dict[str, int]:
    policies = {
        tables.logs: settings.telemetry_log_retention_days,
        tables.metrics: settings.telemetry_metric_retention_days,
        tables.traces: settings.telemetry_trace_retention_days,
        tables.errors: settings.telemetry_error_retention_days,
        tables.batches: max(settings.telemetry_receipt_retention_days, settings.telemetry_error_retention_days),
    }
    now = datetime.now(UTC)
    deleted = {}
    for table, days in policies.items():
        time = table.c.timestamp if "timestamp" in table.c else table.c.received_at
        keys = select(table.c.id).where(time < now - timedelta(days=days)).order_by(time, table.c.id).limit(chunk_size)
        statement = delete(table).where(table.c.id.in_(keys))

        def remove_chunk() -> int:
            with engine.begin() as connection:
                return connection.execute(statement).rowcount

        deleted[table.name] = 0
        for _ in range(max_chunks):
            count = retry_database(remove_chunk)
            deleted[table.name] += count
            if count < chunk_size:
                break
    return deleted
