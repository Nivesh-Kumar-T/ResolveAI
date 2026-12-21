"""Account and security audit records. Session verifiers are stored separately in Redis."""
from sqlalchemy import Boolean, Column, DateTime, Integer, String, Table, CheckConstraint, Index
from app.database import Base

accounts = Table("security_accounts", Base.metadata,
    Column("username", String(64), primary_key=True),
    Column("password_hash", String(256), nullable=False),
    Column("role", String(16), nullable=False),
    Column("enabled", Boolean, nullable=False),
    Column("session_epoch", Integer, nullable=False),
    CheckConstraint("role IN ('viewer','operator','reviewer','admin')", name="ck_security_role"))

audit_events = Table("security_audit_events", Base.metadata,
    Column("id", String(32), primary_key=True),
    Column("timestamp", DateTime(timezone=True), nullable=False),
    Column("actor", String(96), nullable=False),
    Column("action", String(100), nullable=False),
    Column("status_code", Integer, nullable=False),
    Column("request_id", String(32), nullable=False),
    Index("ix_security_audit_time", "timestamp", "id"))
