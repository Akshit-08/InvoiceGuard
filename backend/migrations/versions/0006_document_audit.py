"""Append-only document access history."""

import sqlalchemy as sa
from alembic import op

revision = "0006_document_audit"
down_revision = "0005_procurement"


def upgrade() -> None:
    op.create_table(
        "document_events",
        sa.Column("organization_id", sa.Uuid, primary_key=True),
        sa.Column("request_id", sa.Uuid, primary_key=True),
        sa.Column("document_id", sa.Uuid, nullable=False),
        sa.Column("actor", sa.Uuid),
        sa.Column("action", sa.Text, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["ledgerflow.documents.organization_id", "ledgerflow.documents.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "actor"],
            ["ledgerflow.memberships.organization_id", "ledgerflow.memberships.user_id"],
        ),
        sa.CheckConstraint(
            "(action='cleanup' AND actor IS NULL) OR (actor IS NOT NULL AND action IN ('reserved','verified','download_authorized'))",
            name="event_actor",
        ),
        schema="ledgerflow",
    )
    op.execute("ALTER TABLE ledgerflow.document_events ENABLE ROW LEVEL SECURITY")
    scope = "organization_id=NULLIF(current_setting('lf.org',true),'')::uuid"
    op.execute(f"""CREATE POLICY audit_read ON ledgerflow.document_events FOR SELECT USING (
        {scope} AND ledgerflow.my_roles() && ARRAY['admin','auditor']::text[])""")
    op.execute(f"""CREATE POLICY audit_append ON ledgerflow.document_events FOR INSERT WITH CHECK (
        {scope} AND actor=NULLIF(current_setting('lf.actor',true),'')::uuid
        AND EXISTS (SELECT FROM ledgerflow.documents d WHERE d.organization_id=document_events.organization_id AND d.id=document_events.document_id
        AND ((action='download_authorized' AND d.job_id IS NOT NULL)
        OR (action IN ('reserved','verified') AND d.creator=document_events.actor AND ledgerflow.my_roles() && ARRAY['admin','accountant']::text[]))))""")

    # Restrict the maintenance login to expired, unverified rows even without a web session.
    eligible = """current_user='lf_cleanup' AND job_id IS NULL
        AND expires_at < now()-interval '3 hours'"""
    op.execute(
        f"""CREATE POLICY cleanup_candidates ON ledgerflow.documents FOR SELECT USING ({eligible})"""
    )
    op.execute(f"""CREATE POLICY mark_clean ON ledgerflow.documents FOR UPDATE USING ({eligible} AND NOT cleaned)
        WITH CHECK (current_user='lf_cleanup' AND cleaned AND job_id IS NULL)""")
    op.execute("""CREATE POLICY record_cleanup ON ledgerflow.document_events FOR INSERT
        WITH CHECK (current_user='lf_cleanup' AND action='cleanup' AND actor IS NULL)""")


def downgrade() -> None:
    op.execute("DROP POLICY cleanup_candidates ON ledgerflow.documents")
    op.execute("DROP POLICY mark_clean ON ledgerflow.documents")
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT FROM ledgerflow.document_events) THEN
        RAISE EXCEPTION 'Refusing to drop nonempty document history'; END IF; END $$""")
    op.drop_table("document_events", schema="ledgerflow")
