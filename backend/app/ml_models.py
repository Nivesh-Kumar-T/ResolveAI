from sqlalchemy import CheckConstraint, Column, DateTime, Float, ForeignKey, Index, Integer, String, Table, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from app.database import Base

incidents = Table(
    "ml_incidents", Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("group_key", String(140), nullable=False),
    Column("first_seen_at", DateTime(timezone=True), nullable=False),
    Column("last_seen_at", DateTime(timezone=True), nullable=False),
    Column("closed_at", DateTime(timezone=True)),
    Column("lifecycle_state", String(20), nullable=False, server_default="DETECTED"),
    Column("review_version", Integer, nullable=False, server_default="0"),
    Column("history_job_id", Uuid),
    CheckConstraint("lifecycle_state IN ('DETECTED','INVESTIGATING','REVIEW_REQUIRED','ACKNOWLEDGED','RESOLVED','CLOSED')",
                    name="ck_incident_lifecycle"),
    Index("ix_ml_incidents_lifecycle", "lifecycle_state", "last_seen_at"),
    Column("affected_services", JSONB, nullable=False),
    Column("anomaly_count", Integer, nullable=False),
    Column("peak_score", Float, nullable=False),
    Index("ix_ml_incidents_last_seen", "last_seen_at", "id"),
    Index("ix_ml_incidents_group", "group_key", "last_seen_at"),
)

anomalies = Table(
    "ml_anomalies", Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("service_name", String(128), nullable=False),
    Column("window_start", DateTime(timezone=True), nullable=False),
    Column("window_end", DateTime(timezone=True), nullable=False),
    Column("score", Float, nullable=False),
    Column("threshold", Float, nullable=False),
    Column("model_version", String(80), nullable=False),
    Column("features", JSONB, nullable=False),
    Column("incident_id", ForeignKey("ml_incidents.id")),
    UniqueConstraint("service_name", "window_end", name="uq_ml_anomaly_service_window"),
    Index("ix_ml_anomalies_end", "window_end", "id"),
    Index("ix_ml_anomalies_service", "service_name", "window_end", "id"),
    Index("ix_ml_anomalies_incident", "incident_id", "window_end"),
)

inference_state = Table(
    "ml_inference_state", Base.metadata,
    Column("id", String(32), primary_key=True),
    Column("watermark", DateTime(timezone=True), nullable=False),
    Column("model_version", String(80), nullable=False),
)
