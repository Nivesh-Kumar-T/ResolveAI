"""Durable investigation checkpoints and bounded event history."""
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Table, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from app.database import Base

investigations = Table(
    "investigations", Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("incident_id", Uuid, ForeignKey("ml_incidents.id", ondelete="CASCADE"), nullable=False, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("status", String(20), nullable=False),
    Column("cancel_requested", Boolean, nullable=False, server_default="false"),
    Column("sequence", Integer, nullable=False),
    Column("state", JSONB, nullable=False),
)

checkpoints = Table(
    "investigation_checkpoints", Base.metadata,
    Column("investigation_id", Uuid, ForeignKey("investigations.id", ondelete="CASCADE"), primary_key=True),
    Column("sequence", Integer, primary_key=True),
    Column("timestamp", DateTime(timezone=True), nullable=False),
    Column("event", String(40), nullable=False),
    Column("summary", String(300), nullable=False),
    Column("status", String(20), nullable=False),
    Column("state", JSONB, nullable=False),
)
