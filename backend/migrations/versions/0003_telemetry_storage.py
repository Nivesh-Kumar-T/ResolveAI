"""Add indexed telemetry tables, batch receipts and dead letters."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003_telemetry_storage"
down_revision = "0002_testbed_state"
branch_labels = None
depends_on = None


def signal_columns():
    return (
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("service_name", sa.String(128), nullable=False),
        sa.Column("correlation_id", sa.String(128)),
        sa.Column("attributes", JSONB, nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
    )


def upgrade() -> None:
    op.create_table(
        "telemetry_logs", *signal_columns(),
        sa.Column("severity", sa.String(8), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("trace_id", sa.String(32)),
        sa.Column("span_id", sa.String(16)),
    )
    op.create_table(
        "telemetry_metrics", *signal_columns(),
        sa.Column("metric_name", sa.String(200), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=False),
    )
    op.create_table(
        "telemetry_traces", *signal_columns(),
        sa.Column("trace_id", sa.String(32), nullable=False),
        sa.Column("span_id", sa.String(16), nullable=False),
        sa.Column("parent_span_id", sa.String(16)),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("span_kind", sa.String(32), nullable=False),
        sa.Column("end_timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
    )
    for signal, extra_indexes in (
        ("logs", {"severity": "severity"}),
        ("metrics", {"name": "metric_name"}),
        ("traces", {"trace": "trace_id"}),
    ):
        table = f"telemetry_{signal}"
        op.create_index(f"ix_{table}_time", table, ["timestamp", "id"])
        for name, column in {"service": "service_name", "correlation": "correlation_id", **extra_indexes}.items():
            op.create_index(f"ix_{table}_{name}", table, [column, "timestamp", "id"])
    op.create_table(
        "telemetry_batches",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("inserted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicates", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rejected", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_telemetry_batches_received", "telemetry_batches", ["received_at", "id"])
    op.create_table(
        "telemetry_dead_letters",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("batch_id", sa.String(64), sa.ForeignKey("telemetry_batches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("record_number", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_telemetry_dead_letters_received", "telemetry_dead_letters", ["received_at", "id"])
    op.create_index("ix_telemetry_dead_letters_batch", "telemetry_dead_letters", ["batch_id"])


def downgrade() -> None:
    for table in ("telemetry_dead_letters", "telemetry_batches", "telemetry_traces", "telemetry_metrics", "telemetry_logs"):
        op.drop_table(table)
