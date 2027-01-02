"""Bounded retries, durable sweep and audited replay."""

import sqlalchemy as sa
from alembic import op

from backend.app.modules.jobs.recovery_v1 import replays

revision = "0013_recovery"
down_revision = "0012_heartbeats"

FUNCTIONS = ("queue_again", "retry_attempt", "recover_jobs", "replay_job")


def upgrade() -> None:
    op.execute(sa.schema.CreateTable(replays))
    op.execute("ALTER TABLE ledgerflow.job_replays ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON ledgerflow.job_replays FROM PUBLIC")
    op.execute("""CREATE POLICY replay_read ON ledgerflow.job_replays FOR SELECT USING (
        organization_id=NULLIF(current_setting('lf.org',true),'')::uuid
        AND ledgerflow.my_roles() && ARRAY['admin','auditor']::text[])""")
    # Private helper. Callers hold the job lock throughout each state transition.
    op.execute("""CREATE FUNCTION ledgerflow.queue_again(org uuid, job uuid, code text)
        RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
        DECLARE n integer;
        BEGIN
          UPDATE ledgerflow.jobs SET status='queued',ready_at=now(),completed_at=NULL
            WHERE organization_id=org AND id=job RETURNING attempt_count INTO n;
          INSERT INTO ledgerflow.outbox(organization_id,job_id) VALUES(org,job)
            ON CONFLICT (organization_id,job_id) DO UPDATE SET dispatched_at=NULL,ready_at=now();
          INSERT INTO ledgerflow.job_events(organization_id,job_id,sequence,status,attempt,reason_code)
            SELECT org,job,max(sequence)+1,'queued',nullif(n,0),code FROM ledgerflow.job_events
              WHERE organization_id=org AND job_id=job;
        END $$""")
    op.execute("""CREATE FUNCTION ledgerflow.retry_attempt(org uuid, worker uuid, job uuid,
        n integer, token uuid, digest text, code text, delay_seconds integer)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        DECLARE used integer; stage text; due timestamptz;
        BEGIN
          IF code IS NULL OR code NOT IN ('TIMEOUT','TRANSIENT','LEASE_EXPIRED')
            OR delay_seconds IS NULL OR delay_seconds NOT BETWEEN 0 AND 2147483647
            THEN RETURN false; END IF;
          PERFORM 1 FROM ledgerflow.jobs WHERE organization_id=org AND id=job
            AND attempt_count=n AND input_digest=digest AND operation='extract'
            AND pipeline_version='extraction.v1' AND document_revision=1
            AND status IN ('claimed','extracting','analyzing') FOR UPDATE;
          IF NOT FOUND THEN RETURN false; END IF;
          UPDATE ledgerflow.job_attempts SET finished_at=clock_timestamp(),error_code=code
            WHERE organization_id=org AND job_id=job AND attempt=n AND worker_id=worker
              AND lease_id=token AND finished_at IS NULL
              AND (lease_expires_at<=clock_timestamp())=(code='LEASE_EXPIRED');
          IF NOT FOUND THEN RETURN false; END IF;
          SELECT n-coalesce(max(after_attempt),0) INTO used FROM ledgerflow.job_replays
            WHERE organization_id=org AND job_id=job;
          stage := CASE WHEN used<3 THEN 'retry_wait' ELSE 'failed' END;
          due := clock_timestamp()+make_interval(secs=>greatest(delay_seconds,
            (CASE WHEN used=1 THEN 5 ELSE 10 END)*(1+random()*0.25)));
          UPDATE ledgerflow.jobs SET status=stage,ready_at=due,
            completed_at=CASE WHEN stage='failed' THEN clock_timestamp() END
            WHERE organization_id=org AND id=job;
          INSERT INTO ledgerflow.job_events(organization_id,job_id,sequence,status,attempt,reason_code)
            SELECT org,job,max(sequence)+1,stage,n,code FROM ledgerflow.job_events
              WHERE organization_id=org AND job_id=job;
          RETURN true;
        END $$""")
    op.execute("""CREATE FUNCTION ledgerflow.recover_jobs(org uuid) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        DECLARE j record; total integer := 0;
        BEGIN
          FOR j IN SELECT q.*,a.worker_id,a.lease_id FROM ledgerflow.jobs q
            LEFT JOIN ledgerflow.job_attempts a ON a.organization_id=q.organization_id
              AND a.job_id=q.id AND a.attempt=q.attempt_count AND a.finished_at IS NULL
            LEFT JOIN ledgerflow.outbox o ON o.organization_id=q.organization_id AND o.job_id=q.id
            WHERE q.organization_id=org AND q.operation='extract'
              AND q.pipeline_version='extraction.v1' AND q.document_revision=1 AND (
              (q.status IN ('claimed','extracting','analyzing') AND a.lease_expires_at<=now())
              OR (q.status='retry_wait' AND q.ready_at<=now())
              OR (q.status='queued' AND q.ready_at<=now() AND
                (o.job_id IS NULL OR o.dispatched_at IS NOT NULL OR o.ready_at>now())))
            ORDER BY q.ready_at,q.id LIMIT 100 FOR UPDATE OF q SKIP LOCKED
          LOOP
            IF j.status IN ('queued','retry_wait') THEN
              PERFORM ledgerflow.queue_again(org,j.id,
                CASE WHEN j.status='queued' THEN 'OUTBOX_REPAIRED' ELSE 'AUTO_RETRY' END);
            ELSIF NOT ledgerflow.retry_attempt(org,j.worker_id,j.id,j.attempt_count,
                j.lease_id,j.input_digest,'LEASE_EXPIRED',0) THEN CONTINUE;
            END IF;
            total := total+1;
          END LOOP;
          RETURN total;
        END $$""")
    op.execute("""CREATE FUNCTION ledgerflow.replay_job(job uuid,n integer,request_id uuid)
        RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
        DECLARE org uuid := nullif(current_setting('lf.org',true),'')::uuid;
          member_id uuid := nullif(current_setting('lf.actor',true),'')::uuid;
          j ledgerflow.jobs%ROWTYPE; code text;
        BEGIN
          IF NOT coalesce(ledgerflow.my_roles() && ARRAY['admin','accountant']::text[],false)
            THEN RETURN false; END IF;
          SELECT * INTO j FROM ledgerflow.jobs WHERE organization_id=org AND id=job FOR UPDATE;
          IF NOT FOUND THEN RETURN false; END IF;
          IF EXISTS(SELECT FROM ledgerflow.job_replays WHERE organization_id=org
            AND actor=member_id AND request_key=request_id AND job_id=job AND after_attempt=n)
            THEN RETURN true; END IF;
          IF j.status<>'failed' OR j.attempt_count<>n OR j.operation<>'extract'
            OR j.pipeline_version<>'extraction.v1' OR j.document_revision<>1
            OR NOT EXISTS(SELECT FROM ledgerflow.documents d WHERE d.organization_id=org
              AND d.id=j.document_id AND d.job_id=job AND d.digest=j.input_digest AND NOT d.cleaned)
            THEN RETURN false; END IF;
          SELECT error_code INTO code FROM ledgerflow.job_attempts WHERE organization_id=org
            AND job_id=job AND attempt=n AND finished_at IS NOT NULL;
          IF code IS NULL OR code NOT IN ('TIMEOUT','TRANSIENT','LEASE_EXPIRED')
            THEN RETURN false; END IF;
          INSERT INTO ledgerflow.job_replays(organization_id,job_id,after_attempt,actor,request_key,reason_code)
            VALUES(org,job,n,member_id,request_id,code) ON CONFLICT DO NOTHING;
          IF NOT FOUND THEN RETURN false; END IF;
          PERFORM ledgerflow.queue_again(org,job,'MANUAL_RETRY');
          RETURN true;
        END $$""")
    for name in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION ledgerflow.{name} FROM PUBLIC")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM ledgerflow.job_replays)
        OR EXISTS(SELECT FROM ledgerflow.jobs WHERE status='retry_wait')
        THEN RAISE EXCEPTION 'Refusing to discard recovery history or waiting jobs'; END IF; END $$""")
    for name in reversed(FUNCTIONS):
        op.execute(f"DROP FUNCTION ledgerflow.{name}")
    op.drop_table("job_replays", schema="ledgerflow")
