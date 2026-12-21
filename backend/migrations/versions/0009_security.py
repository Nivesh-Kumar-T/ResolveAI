"""Accounts, append-only security audit and scoped telemetry indexes."""
from alembic import op
import sqlalchemy as sa

revision = "0009_security"
down_revision = "0008_incident_review"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("security_accounts",
        sa.Column("username", sa.String(64), primary_key=True),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("session_epoch", sa.Integer(), nullable=False),
        sa.CheckConstraint("role IN ('viewer','operator','reviewer','admin')", name="ck_security_role"))
    op.create_table("security_audit_events",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(96), nullable=False),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(32), nullable=False))
    op.create_index("ix_security_audit_time", "security_audit_events", ["timestamp", "id"])
    op.execute("CREATE FUNCTION reject_security_audit_mutation() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Security audit is append-only'; END $$")
    op.execute("CREATE TRIGGER security_audit_immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON security_audit_events FOR EACH STATEMENT EXECUTE FUNCTION reject_security_audit_mutation()")
    op.create_index("ix_telemetry_metrics_service_name_time", "telemetry_metrics", ["service_name", "metric_name", "timestamp"])
    op.create_index("ix_telemetry_traces_server_time", "telemetry_traces", ["timestamp", "service_name"],
                    postgresql_where=sa.text("span_kind = 'SERVER'"))


def downgrade():
    op.drop_index("ix_telemetry_traces_server_time", table_name="telemetry_traces")
    op.drop_index("ix_telemetry_metrics_service_name_time", table_name="telemetry_metrics")
    op.drop_table("security_audit_events")
    op.execute("DROP FUNCTION reject_security_audit_mutation()")
    op.drop_table("security_accounts")
