"""Record liveness separately from processing attempts and lease renewal."""

import sqlalchemy as sa
from alembic import op

from backend.app.modules.jobs.heartbeat_v1 import heartbeats

revision = "0012_heartbeats"
down_revision = "0011_worker"


def upgrade() -> None:
    op.execute(sa.schema.CreateTable(heartbeats))
    op.execute("ALTER TABLE ledgerflow.worker_heartbeats ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON ledgerflow.worker_heartbeats FROM PUBLIC")
    op.execute("""CREATE FUNCTION ledgerflow.worker_heartbeat(org uuid, worker uuid) RETURNS void
        LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
          INSERT INTO ledgerflow.worker_heartbeats(organization_id,worker_id,last_seen_at)
            VALUES(org,worker,clock_timestamp())
          ON CONFLICT (organization_id,worker_id)
            DO UPDATE SET last_seen_at=clock_timestamp()
        $$""")
    op.execute("""CREATE FUNCTION ledgerflow.processing_availability(worker uuid) RETURNS text
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
          SELECT CASE
            WHEN h.last_seen_at <= statement_timestamp() - interval '90 seconds' THEN 'offline'
            WHEN EXISTS (
              SELECT FROM ledgerflow.job_attempts a
              WHERE a.organization_id=h.organization_id AND a.worker_id=h.worker_id
                AND a.finished_at IS NULL AND a.lease_expires_at > statement_timestamp()
            ) THEN 'busy'
            ELSE 'online'
          END
          FROM ledgerflow.worker_heartbeats h
          WHERE h.organization_id=NULLIF(current_setting('lf.org',true),'')::uuid
            AND h.worker_id=worker
            AND ledgerflow.my_roles() && ARRAY['accountant','admin','auditor']::text[]
        $$""")
    op.execute("REVOKE ALL ON FUNCTION ledgerflow.worker_heartbeat(uuid,uuid) FROM PUBLIC")
    op.execute("REVOKE ALL ON FUNCTION ledgerflow.processing_availability(uuid) FROM PUBLIC")


def downgrade() -> None:
    # Liveness is ephemeral. Job and attempt history remain untouched.
    op.execute("DROP FUNCTION ledgerflow.processing_availability(uuid)")
    op.execute("DROP FUNCTION ledgerflow.worker_heartbeat(uuid,uuid)")
    op.drop_table("worker_heartbeats", schema="ledgerflow")
