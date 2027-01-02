"""Scoped worker operations. The runtime login retains no direct queue writes."""

import sqlalchemy as sa
from alembic import op

from backend.app.modules.jobs.results_v1 import results

revision = "0011_worker"
down_revision = "0010_jobs"


def upgrade() -> None:
    op.execute(sa.schema.CreateTable(results))
    op.execute("ALTER TABLE ledgerflow.job_results ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON ledgerflow.job_results FROM PUBLIC")
    op.execute("""CREATE POLICY result_review ON ledgerflow.job_results FOR SELECT USING (
        organization_id=NULLIF(current_setting('lf.org',true),'')::uuid
        AND ledgerflow.my_roles() && ARRAY['accountant','auditor','manager','finance_head']::text[]
        AND EXISTS (SELECT FROM ledgerflow.documents d WHERE d.organization_id=job_results.organization_id
          AND d.id=job_results.document_id AND d.job_id=job_results.job_id))""")
    op.execute("""CREATE FUNCTION ledgerflow.claim_job(org uuid, worker uuid) RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        DECLARE j ledgerflow.jobs%ROWTYPE; token uuid := gen_random_uuid();
        BEGIN
          SELECT q.* INTO j FROM ledgerflow.jobs q
            JOIN ledgerflow.outbox o ON o.organization_id=q.organization_id AND o.job_id=q.id
            WHERE q.organization_id=org AND q.status='queued' AND q.operation='extract'
              AND q.pipeline_version='extraction.v1' AND q.document_revision=1
              AND o.dispatched_at IS NULL AND o.ready_at<=now() AND q.ready_at<=now()
            ORDER BY o.ready_at,q.id LIMIT 1 FOR UPDATE OF q,o SKIP LOCKED;
          IF NOT FOUND THEN RETURN NULL; END IF;
          UPDATE ledgerflow.jobs SET status='claimed',attempt_count=attempt_count+1
            WHERE organization_id=org AND id=j.id RETURNING * INTO j;
          UPDATE ledgerflow.outbox SET dispatched_at=clock_timestamp()
            WHERE organization_id=org AND job_id=j.id;
          INSERT INTO ledgerflow.job_attempts(organization_id,job_id,attempt,worker_id,lease_id,lease_expires_at)
            VALUES(org,j.id,j.attempt_count,worker,token,clock_timestamp()+interval '120 seconds');
          INSERT INTO ledgerflow.job_events(organization_id,job_id,sequence,status,attempt)
            SELECT org,j.id,max(sequence)+1,'claimed',j.attempt_count FROM ledgerflow.job_events
              WHERE organization_id=org AND job_id=j.id;
          RETURN jsonb_build_object('job_id',j.id,'attempt',j.attempt_count,'lease_id',token,'digest',j.input_digest);
        END $$""")
    op.execute("""CREATE FUNCTION ledgerflow.worker_step(
        org uuid, worker uuid, job uuid, number integer, token uuid, digest text,
        action text, reason text, proposal jsonb, images bytea[]) RETURNS jsonb
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        DECLARE j ledgerflow.jobs%ROWTYPE; d ledgerflow.documents%ROWTYPE; stage text;
        BEGIN
          SELECT * INTO j FROM ledgerflow.jobs WHERE organization_id=org AND id=job
            AND attempt_count=number AND input_digest=digest AND operation='extract'
            AND document_revision=1 AND pipeline_version='extraction.v1'
            AND status IN ('claimed','extracting','analyzing') FOR UPDATE;
          IF NOT FOUND THEN RETURN NULL; END IF;
          PERFORM 1 FROM ledgerflow.job_attempts WHERE organization_id=org AND job_id=job
            AND attempt=number AND worker_id=worker AND lease_id=token AND finished_at IS NULL
            AND lease_expires_at>clock_timestamp() FOR UPDATE;
          IF NOT FOUND THEN RETURN NULL; END IF;
          SELECT * INTO d FROM ledgerflow.documents WHERE organization_id=org AND id=j.document_id
            AND job_id=job AND documents.digest=j.input_digest AND NOT cleaned;
          IF NOT FOUND THEN RETURN NULL; END IF;
          IF action='renew' THEN
            UPDATE ledgerflow.job_attempts SET lease_expires_at=clock_timestamp()+interval '120 seconds'
              WHERE organization_id=org AND job_id=job AND attempt=number;
            RETURN '{}'::jsonb;
          ELSIF action='source' AND j.status IN ('claimed','extracting') THEN
            stage := 'extracting';
          ELSIF action='complete' AND j.status='extracting'
             AND proposal->>'version'=j.pipeline_version AND images IS NOT NULL THEN
            stage := 'complete';
            INSERT INTO ledgerflow.job_results(organization_id,job_id,document_id,attempt,extraction,previews)
              VALUES(org,job,d.id,number,proposal,images);
          ELSIF action='fail' AND reason IN ('SOURCE','DECODE','INVALID_RESULT','TIMEOUT') THEN
            stage := 'failed';
          ELSE RETURN NULL;
          END IF;
          IF stage IN ('complete','failed') THEN
            UPDATE ledgerflow.job_attempts SET finished_at=clock_timestamp(),error_code=reason
              WHERE organization_id=org AND job_id=job AND attempt=number;
          END IF;
          IF stage<>j.status THEN
            UPDATE ledgerflow.jobs SET status=stage,
              completed_at=CASE WHEN stage IN ('complete','failed') THEN clock_timestamp() END
              WHERE organization_id=org AND id=job;
            INSERT INTO ledgerflow.job_events(organization_id,job_id,sequence,status,attempt,reason_code)
              SELECT org,job,max(sequence)+1,stage,number,reason FROM ledgerflow.job_events
                WHERE organization_id=org AND job_id=job;
          END IF;
          RETURN jsonb_build_object('document_id',d.id,'mime',d.mime,'size',d.size);
        END $$""")
    for function in ("claim_job", "worker_step"):
        op.execute(f"REVOKE ALL ON FUNCTION ledgerflow.{function} FROM PUBLIC")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM ledgerflow.job_attempts)
      THEN RAISE EXCEPTION 'Refusing to drop nonempty worker history'; END IF; END $$""")
    op.execute("DROP FUNCTION ledgerflow.worker_step")
    op.execute("DROP FUNCTION ledgerflow.claim_job")
    op.drop_table("job_results", schema="ledgerflow")
