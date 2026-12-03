"""Add the inference watermark and deduplicated anomaly and incident storage."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004_detection"
down_revision = "0003_telemetry_storage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ml_incidents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("group_key", sa.String(140), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("affected_services", JSONB, nullable=False),
        sa.Column("anomaly_count", sa.Integer(), nullable=False),
        sa.Column("peak_score", sa.Float(), nullable=False),
    )
    op.create_index("ix_ml_incidents_last_seen", "ml_incidents", ["last_seen_at", "id"])
    op.create_index("ix_ml_incidents_group", "ml_incidents", ["group_key", "last_seen_at"])
    op.create_table(
        "ml_anomalies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("service_name", sa.String(128), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("threshold", sa.Float(), nullable=False),
        sa.Column("model_version", sa.String(80), nullable=False),
        sa.Column("features", JSONB, nullable=False),
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("ml_incidents.id")),
        sa.UniqueConstraint("service_name", "window_end", name="uq_ml_anomaly_service_window"),
    )
    op.create_index("ix_ml_anomalies_end", "ml_anomalies", ["window_end", "id"])
    op.create_index("ix_ml_anomalies_service", "ml_anomalies", ["service_name", "window_end", "id"])
    op.create_index("ix_ml_anomalies_incident", "ml_anomalies", ["incident_id", "window_end"])
    op.create_table(
        "ml_inference_state",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("watermark", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model_version", sa.String(80), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("ml_inference_state")
    op.drop_table("ml_anomalies")
    op.drop_table("ml_incidents")
