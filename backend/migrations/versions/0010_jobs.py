"""Persist the existing verified document IDs as durable extraction jobs."""

import sqlalchemy as sa
from alembic import op

from backend.app.modules.jobs.schema_v1 import events, jobs, tables

revision = "0010_jobs"
down_revision = "0009_reviews"


def enqueue(source: str) -> str:
    # Reuse the exact same statements for old and newly verified documents.
    return f"""
        WITH inputs AS (
          SELECT organization_id, id AS document_id, job_id, digest, creator, request_key
          FROM {source} WHERE job_id IS NOT NULL
        ), queued AS (
          INSERT INTO ledgerflow.jobs
            (organization_id,id,document_id,document_revision,input_digest,operation,pipeline_version)
          SELECT organization_id,job_id,document_id,1,digest,'extract','extraction.v1' FROM inputs
          RETURNING organization_id,id
        ), history AS (
          INSERT INTO ledgerflow.job_events (organization_id,job_id,sequence,status)
          SELECT organization_id,id,1,'queued' FROM queued
        ), requests AS (
          INSERT INTO ledgerflow.idempotency_records
            (organization_id,actor,operation,request_key,job_id)
          SELECT organization_id,creator,'extract',request_key,job_id FROM inputs
        )
        INSERT INTO ledgerflow.outbox (organization_id,job_id)
        SELECT organization_id,id FROM queued;
    """


def upgrade() -> None:
    # Block concurrent finalization until both the backfill and trigger are visible.
    op.execute("LOCK TABLE ledgerflow.documents IN SHARE ROW EXCLUSIVE MODE")
    for table in tables:
        op.execute(sa.schema.CreateTable(table))
        for index in sorted(table.indexes, key=lambda idx: idx.name):
            op.execute(sa.schema.CreateIndex(index))
        target = "ledgerflow." + table.name
        op.execute(f"ALTER TABLE {target} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON {target} FROM PUBLIC")
        if table in (jobs, events):
            op.execute(f"""CREATE POLICY job_read ON {target} FOR SELECT USING (
                organization_id = NULLIF(current_setting('lf.org',true),'')::uuid
                AND ledgerflow.my_roles() && ARRAY['admin','accountant','auditor']::text[]
            )""")
    op.execute(enqueue("ledgerflow.documents"))
    # Only this trigger can write the queue on behalf of the restricted API role.
    op.execute(f"""CREATE FUNCTION ledgerflow.enqueue_document() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        BEGIN
          IF TG_RELID <> 'ledgerflow.documents'::regclass THEN
            RAISE EXCEPTION 'Unexpected queue source';
          END IF;
          {enqueue("(SELECT NEW.*) AS verified")}
          RETURN NULL;
        END $$""")
    op.execute("REVOKE ALL ON FUNCTION ledgerflow.enqueue_document() FROM PUBLIC")
    op.execute("""CREATE TRIGGER enqueue_document AFTER UPDATE OF job_id ON ledgerflow.documents
        FOR EACH ROW WHEN (OLD.job_id IS NULL AND NEW.job_id IS NOT NULL)
        EXECUTE FUNCTION ledgerflow.enqueue_document()""")


def downgrade() -> None:
    op.execute("LOCK TABLE ledgerflow.documents IN SHARE ROW EXCLUSIVE MODE")
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM ledgerflow.jobs)
        THEN RAISE EXCEPTION 'Refusing to drop nonempty processing queue'; END IF; END $$""")
    op.execute("DROP TRIGGER enqueue_document ON ledgerflow.documents")
    op.execute("DROP FUNCTION ledgerflow.enqueue_document()")
    for table in reversed(tables):
        op.drop_table(table.name, schema="ledgerflow")
