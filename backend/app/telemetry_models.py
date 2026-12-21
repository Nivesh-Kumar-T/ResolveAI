"""Storage tables for each telemetry signal and the ingestion ledger."""

from sqlalchemy import (
    BigInteger, Column, DateTime, Float, ForeignKey, Index, Integer, String, Table, Text, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.database import Base


def signal_columns() -> tuple:
    return (
        Column("id", String(64), primary_key=True),
        Column("timestamp", DateTime(timezone=True), nullable=False),
        Column("service_name", String(128), nullable=False),
        Column("correlation_id", String(128)),
        Column("attributes", JSONB, nullable=False),
        Column("source", String(32), nullable=False),
    )


logs = Table(
    "telemetry_logs", Base.metadata, *signal_columns(),
    Column("severity", String(8), nullable=False),
    Column("message", Text, nullable=False),
    Column("trace_id", String(32)),
    Column("span_id", String(16)),
    Index("ix_telemetry_logs_time", "timestamp", "id"),
    Index("ix_telemetry_logs_service", "service_name", "timestamp", "id"),
    Index("ix_telemetry_logs_severity", "severity", "timestamp", "id"),
    Index("ix_telemetry_logs_correlation", "correlation_id", "timestamp", "id"),
)

metrics = Table(
    "telemetry_metrics", Base.metadata, *signal_columns(),
    Column("metric_name", String(200), nullable=False),
    Column("metric_value", Float, nullable=False),
    Index("ix_telemetry_metrics_time", "timestamp", "id"),
    Index("ix_telemetry_metrics_service", "service_name", "timestamp", "id"),
    Index("ix_telemetry_metrics_name", "metric_name", "timestamp", "id"),
    Index("ix_telemetry_metrics_correlation", "correlation_id", "timestamp", "id"),
    Index("ix_telemetry_metrics_service_name_time", "service_name", "metric_name", "timestamp"),
)

traces = Table(
    "telemetry_traces", Base.metadata, *signal_columns(),
    Column("trace_id", String(32), nullable=False),
    Column("span_id", String(16), nullable=False),
    Column("parent_span_id", String(16)),
    Column("name", String(300), nullable=False),
    Column("span_kind", String(32), nullable=False),
    Column("end_timestamp", DateTime(timezone=True), nullable=False),
    Column("status", String(16), nullable=False),
    Index("ix_telemetry_traces_time", "timestamp", "id"),
    Index("ix_telemetry_traces_service", "service_name", "timestamp", "id"),
    Index("ix_telemetry_traces_trace", "trace_id", "timestamp", "id"),
    Index("ix_telemetry_traces_correlation", "correlation_id", "timestamp", "id"),
    Index("ix_telemetry_traces_server_time", "timestamp", "service_name", postgresql_where=text("span_kind = 'SERVER'")),
)

batches = Table(
    "telemetry_batches", Base.metadata,
    Column("id", String(64), primary_key=True),
    Column("source", String(32), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("inserted", Integer, nullable=False, server_default="0"),
    Column("duplicates", Integer, nullable=False, server_default="0"),
    Column("rejected", Integer, nullable=False, server_default="0"),
    Index("ix_telemetry_batches_received", "received_at", "id"),
)

errors = Table(
    "telemetry_dead_letters", Base.metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("batch_id", ForeignKey("telemetry_batches.id", ondelete="CASCADE"), nullable=False),
    Column("record_number", Integer, nullable=False),
    Column("code", String(40), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_telemetry_dead_letters_received", "received_at", "id"),
    Index("ix_telemetry_dead_letters_batch", "batch_id"),
)
