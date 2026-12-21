"""Add human lifecycle and immutable incident audit history."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008_incident_review"
down_revision = "0007_investigations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("ml_incidents", sa.Column("lifecycle_state", sa.String(20), nullable=False, server_default="DETECTED"))
    op.add_column("ml_incidents", sa.Column("review_version", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("ml_incidents", sa.Column("history_job_id", sa.Uuid()))
    op.create_check_constraint("ck_incident_lifecycle", "ml_incidents",
        "lifecycle_state IN ('DETECTED','INVESTIGATING','REVIEW_REQUIRED','ACKNOWLEDGED','RESOLVED','CLOSED')")
    op.create_index("ix_ml_incidents_lifecycle", "ml_incidents", ["lifecycle_state", "last_seen_at"])
    op.create_table("incident_audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("incident_id", sa.Uuid(), sa.ForeignKey("ml_incidents.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(128), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("from_state", sa.String(20)),
        sa.Column("to_state", sa.String(20), nullable=False),
        sa.Column("details", JSONB(), nullable=False),
        sa.UniqueConstraint("incident_id", "version", name="uq_incident_audit_version"))
    # Detector inactivity is independent of human closure. Preserve existing investigations.
    op.execute("""UPDATE ml_incidents i SET lifecycle_state = CASE
        WHEN v.status IN ('completed','cancelled') THEN 'REVIEW_REQUIRED'
        ELSE 'INVESTIGATING' END FROM investigations v WHERE v.incident_id = i.id""")
    op.execute("""INSERT INTO incident_audit_events
        (id, incident_id, version, timestamp, actor, action, from_state, to_state, details)
        SELECT gen_random_uuid(), id, 0, now(), 'system:migration', 'lifecycle_initialized',
               NULL, lifecycle_state, '{}'::jsonb FROM ml_incidents""")
    op.execute("""CREATE FUNCTION reject_incident_audit_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
        RAISE EXCEPTION 'Incident audit history is append-only';
        END; $$""")
    op.execute("""CREATE TRIGGER incident_audit_no_mutation
        BEFORE UPDATE OR DELETE ON incident_audit_events
        FOR EACH ROW EXECUTE FUNCTION reject_incident_audit_mutation()""")
    op.execute("""CREATE TRIGGER incident_audit_no_truncate
        BEFORE TRUNCATE ON incident_audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION reject_incident_audit_mutation()""")


def downgrade():
    op.drop_table("incident_audit_events")
    op.execute("DROP FUNCTION reject_incident_audit_mutation()")
    op.drop_index("ix_ml_incidents_lifecycle", table_name="ml_incidents")
    op.drop_constraint("ck_incident_lifecycle", "ml_incidents", type_="check")
    op.drop_column("ml_incidents", "history_job_id")
    op.drop_column("ml_incidents", "review_version")
    op.drop_column("ml_incidents", "lifecycle_state")
