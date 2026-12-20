"""Add metadata for scoped retrieval over versioned documents."""
import sqlalchemy as sa
from alembic import op

revision = "0006_retrieval"
down_revision = "0005_knowledge"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("kb_versions", sa.Column("service_name", sa.String(128), nullable=False, server_default="shared"))
    op.add_column("kb_versions", sa.Column("document_type", sa.String(32), nullable=False, server_default="other"))
    op.execute("UPDATE kb_versions SET document_type='incident' WHERE lower(filename) LIKE '%.json'")
    op.execute("UPDATE kb_versions SET document_type='runbook' WHERE document_id IN (SELECT id FROM kb_documents WHERE source_key LIKE 'resolveai:runbook:%')")
    op.execute("UPDATE kb_versions SET document_type='documentation' WHERE document_id IN (SELECT id FROM kb_documents WHERE source_key LIKE 'postgresql:%')")
    op.create_index("ix_kb_versions_scope", "kb_versions", ["service_name", "document_type"])


def downgrade():
    op.drop_index("ix_kb_versions_scope", table_name="kb_versions")
    op.drop_column("kb_versions", "document_type")
    op.drop_column("kb_versions", "service_name")
