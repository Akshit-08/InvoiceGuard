# LedgerFlow Phase 4.2 | Durable PostgreSQL queue

InvoiceGuard flags anomalies for human review. It does not determine fraud.

Use fictional documents only. This walkthrough describes the queue before dispatch. For the current upgrade and worker pairing follow [Block 4.3](PHASE_4_WORKER.md). The five counts below are expected to match only before the worker starts consuming jobs.

## Upgrade from Phase 3

Stop the API and any cleanup loop. Confirm the development project and take a restorable database snapshot before migration. The migration temporarily blocks document writes. From the repository root, run each command separately and stop on error.

```powershell
$py = ".\.venv\lf001\source\.venv\Scripts\python.exe"
& $py -m scripts.ledgerflow_supabase upgrade
& $py -m scripts.ledgerflow_supabase serve-storage
```

Use the existing local configuration. Confirm the project reference and enter the database owner password privately at the upgrade prompt. The current upgrade includes 0010_jobs, 0011_worker, 0012_heartbeats and 0013_recovery, refreshes runtime grants and can be repeated. For serving, enter the storage secret and restricted runtime password. On macOS or Linux use the [separate environment setup](PHASE_4_PROCESSING.md) and replace `& $py` with `.venv/api/bin/python`.

Start `npm run dev:ledgerflow --workspace frontend` in a second terminal. Sign in to the existing development workspace.

## Verify the upgrade

1. In the browser network panel, inspect the documents response. Previously verified uploads retain their job IDs. Pending or expired unverified uploads have none.
2. Upload a fictional PDF. Finalization should return HTTP 202 with `id`, `job_id` and `state` set to `queued`. Refresh and confirm both IDs persist.
3. As a document reader, inspect `GET /api/v2/orgs/{org_id}/jobs/{job_id}` and its `/events` subroute using the existing authenticated API session. Expect one queued event at sequence 1. A different workspace must not return those records. Keep tokens private.
4. Verify the queue from the development SQL editor with the read-only query below. Expect equal counts in this block, including verified uploads whose reservation window has since closed.

```sql
SELECT
  (SELECT count(*) FROM ledgerflow.documents WHERE job_id IS NOT NULL) AS verified,
  (SELECT count(*) FROM ledgerflow.jobs) AS jobs,
  (SELECT count(*) FROM ledgerflow.job_events WHERE sequence = 1) AS initial_events,
  (SELECT count(*) FROM ledgerflow.outbox WHERE dispatched_at IS NULL) AS pending,
  (SELECT count(*) FROM ledgerflow.idempotency_records) AS request_keys;
```

5. Reopen an earlier reviewed invoice and check the saved revision and history. Queue insertion does not edit procurement, budget or review records.

## Transaction and recovery

The first assignment of `documents.job_id` creates a job, initial event, reservation key mapping and pending outbox row within the verification transaction. A failed write rolls everything back. Retry finalization with the same document ID after resolving a transient error. A committed replay returns the same job. No invoice bytes, signed URLs or credentials are stored in the queue.

The API can read workspace-scoped jobs and events. Attempts, request mappings and dispatch records are private. Attempts have a unique active lease per job. Block 4.3 will claim work and create the first attempt. Recovery and manual replay follow in Block 4.6.

Downgrading an empty queue is supported. A nonempty queue blocks downgrade. For an application rollback, retain the additive schema and use the earlier API while investigating. Restore a verified snapshot only through a coordinated recovery that accounts for any later writes.
