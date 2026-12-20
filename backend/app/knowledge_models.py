"""Versioned knowledge documents and their searchable chunks."""
from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Column, Computed, DateTime, ForeignKey, Index, Integer, LargeBinary,
    String, Table, Text, UniqueConstraint, Uuid,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from app.database import Base

documents = Table(
    "kb_documents", Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("source_key", String(500), nullable=False, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)
versions = Table(
    "kb_versions", Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("document_id", Uuid, ForeignKey("kb_documents.id", ondelete="CASCADE"), nullable=False),
    Column("number", Integer, nullable=False),
    Column("checksum", String(64), nullable=False),
    Column("filename", String(255), nullable=False),
    Column("source_url", String(1000)),
    Column("license", String(160), nullable=False),
    Column("observed_at", DateTime(timezone=True), nullable=False),
    Column("status", String(20), nullable=False),
    Column("error_code", String(80)),
    Column("payload", LargeBinary),
    Column("embedding_revision", String(80), nullable=False),
    Column("chunk_size", Integer, nullable=False),
    Column("overlap", Integer, nullable=False),
    Column("service_name", String(128), nullable=False, server_default="shared"),
    Column("document_type", String(32), nullable=False, server_default="other"),
    UniqueConstraint("document_id", "number"),
)
chunks = Table(
    "kb_chunks", Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("version_id", Uuid, ForeignKey("kb_versions.id", ondelete="CASCADE"), nullable=False),
    Column("ordinal", Integer, nullable=False),
    Column("page", Integer),
    Column("heading", Text),
    Column("text", Text, nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("embedding", Vector(384), nullable=False),
    Column("search_vector", TSVECTOR, Computed("to_tsvector('english'::regconfig, coalesce(heading, '') || ' ' || text)", persisted=True)),
    UniqueConstraint("version_id", "ordinal"),
)
Index("ix_kb_chunks_search", chunks.c.search_vector, postgresql_using="gin")
Index("ix_kb_chunks_hash", chunks.c.content_hash)
Index("ix_kb_versions_scope", versions.c.service_name, versions.c.document_type)
