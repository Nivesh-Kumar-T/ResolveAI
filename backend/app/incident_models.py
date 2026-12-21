"""Append-only reviewer feedback and lifecycle audit events."""
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Table, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from app.database import Base

audit_events = Table(
    "incident_audit_events", Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("incident_id", ForeignKey("ml_incidents.id"), nullable=False),
    Column("version", Integer, nullable=False),
    Column("timestamp", DateTime(timezone=True), nullable=False),
    Column("actor", String(128), nullable=False),
    Column("action", String(40), nullable=False),
    Column("from_state", String(20)),
    Column("to_state", String(20), nullable=False),
    Column("details", JSONB, nullable=False),
    UniqueConstraint("incident_id", "version", name="uq_incident_audit_version"),
)
