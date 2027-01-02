# LedgerFlow Phase 4.6 | Recovery and manual retry

InvoiceGuard flags anomalies for human review. It does not determine fraud.

## Upgrade a paired development workspace

Use synthetic files. Wait for active jobs to finish, keep Docker Desktop open and run the following from the repository root.

```powershell
docker compose -f compose.worker.yaml stop worker
```

Stop the API with Ctrl+C in its own terminal. Pause any cleanup loop. Take a restorable database backup. Run each command separately, stopping on error.

```powershell
$py = ".\.venv\lf001\source\.venv\Scripts\python.exe"
& $py -m scripts.ledgerflow_supabase upgrade
```

Confirm the intended project and enter the database owner password privately. Expect `Recovery schema ready (0013_recovery).` The upgrade refreshes grants and keeps existing jobs, results and pairing. No key rotation or new bucket is needed.

```powershell
& $py -m scripts.ledgerflow_supabase serve-storage
```

Enter the existing storage secret and restricted runtime password locally. Verify the paired workspace. Leave the API running. In another terminal, use the rebuilt local image. On a fresh machine follow [worker setup](PHASE_4_WORKER.md) and build the current image first.

```powershell
docker compose -f compose.worker.yaml up -d --force-recreate --no-build --pull never
docker compose -f compose.worker.yaml ps
```

Resume any previously running cleanup loop. Refresh [LedgerFlow](http://localhost:5174/login) or start the frontend with `npm run dev:ledgerflow --workspace frontend`.

## Hosted smoke checks

- **A. Upgrade**. Confirm the migration message above, worker online and previous completed documents still ready for review.
- **B. Normal processing**. Upload a new synthetic invoice under Private documents. Expect Ready for review and no retry button on the completed job.
- **C. Reconnect**. With the worker idle, run `docker compose -f compose.worker.yaml stop worker`. Wait about two minutes for offline status. Upload another synthetic invoice. Refresh and confirm it remains queued. Run `docker compose -f compose.worker.yaml start worker`. Expect completion without uploading again.
- **D. Verify results**. Run this read-only query in Supabase SQL Editor. Look for one result per new completed job. An uninterrupted upload normally takes one attempt. The offline wait before a claim consumes no attempt.

```sql
SELECT j.created_at, j.id, j.status, j.attempt_count,
       (SELECT count(*) FROM ledgerflow.job_results r
         WHERE r.organization_id=j.organization_id AND r.job_id=j.id) AS saved_results,
       (SELECT string_agg(coalesce(e.reason_code,e.status), ' -> ' ORDER BY e.sequence)
          FROM ledgerflow.job_events e
         WHERE e.organization_id=j.organization_id AND e.job_id=j.id) AS history
FROM ledgerflow.jobs j
JOIN ledgerflow.organizations o ON o.id=j.organization_id
WHERE o.name='Atlas Demo'
ORDER BY j.created_at DESC LIMIT 10;
```

## What to expect after interruptions

The dispatcher requests recovery at startup and every 30 seconds. Active leases last 120 seconds and renew around the bounded extraction step. After a crash allow for lease expiry, the sweep, backoff and polling. Temporary failures get two automatic retries with minimum delays of 5 and 10 seconds plus jitter. A longer provider Retry-After delays the next automatic attempt. Missing or changed evidence, decode failures and invalid results need human attention.

After transient retries run out, an admin or accountant can choose **Retry processing** under Private documents. This preserves the job ID and previous attempts and starts a fresh retry budget. The audit CSV contains a job.retry row with the actor, timestamp, request key, job, failed attempt and reason code. Never edit live leases or delete evidence to force a failure.

## Recent files unavailable and worker status unknown

A SQLAlchemy QueuePool timeout means requests waited too long to borrow a database connection. The previous local launcher allowed one connection across browser reads and worker requests. The updated server opens connections on demand, keeps up to three and allows one temporary overflow per API process. A five-second checkout timeout returns HTTP 503 DATABASE_BUSY with Retry-After. This timeout covers the pool wait only. Network connection and query durations are separate.

After updating, restart the backend once with Ctrl+C in its terminal and the serve-storage command above. Keep the worker running. Refresh the browser after startup. Recent file reads retry temporary failures with increasing delays. A later successful response clears the warning. Authentication errors require signing in again. Uploads and manual actions are never automatically resubmitted by this change. If errors persist, check the latest API status codes and database connectivity before adding more connections.

## Optional independent sweep

To requeue due work even while both the API and worker are stopped, run this in another terminal with the existing restricted runtime login. It checks the paired workspace every 30 seconds until Ctrl+C. It does no extraction and sends no heartbeat.

```powershell
& .\.venv\lf001\source\.venv\Scripts\python.exe -m scripts.ledgerflow_supabase recover-watch
```

When the laptop is off and no scheduler runs elsewhere, the database keeps work until the dispatcher returns. No hosted scheduler is enabled. Downgrade refuses to discard replay records or waiting retries.
