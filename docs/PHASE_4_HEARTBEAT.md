# LedgerFlow Phase 4.4 | Worker availability

InvoiceGuard flags anomalies for human review. It does not determine fraud.

## Upgrade an existing paired development workspace

Use fictional data only. Finish any active processing first. Stop the worker while the API is still running, then stop the API with Ctrl+C in its terminal. Keep Docker Desktop running. Take a restorable development database snapshot. From the repository root run each command separately and stop on error.

```powershell
docker compose -f compose.worker.yaml stop worker
```

After stopping the API, run these commands in its terminal.

```powershell
$py = ".\.venv\lf001\source\.venv\Scripts\python.exe"
& $py -m scripts.ledgerflow_supabase upgrade
& $py -m scripts.ledgerflow_supabase serve-storage
```

Enter the existing credentials privately when prompted. Expect `Recovery schema ready (0013_recovery).` The upgrade preserves jobs and pairing. Check that the API prints the expected workspace ID. Keep this terminal running. For first-time setup follow the [pairing instructions](PHASE_4_WORKER.md).

In another terminal use the updated local image. On other machines build it first with `docker compose -f compose.worker.yaml build worker`.

```powershell
docker compose -f compose.worker.yaml up -d --force-recreate --no-build --pull never
```

A restart alone reuses the old image. Refresh the running frontend, or start it with `npm run dev:ledgerflow --workspace frontend`. On native Linux use the [Linux override](PHASE_4_WORKER.md#macos-and-linux) for all Compose commands.

## Verify

Open [LedgerFlow](http://localhost:5174/login) as a document reader in the paired workspace. Find **Private documents** and click **Check worker**. No new invoice is required.

1. Expect **Worker online** after startup. **Worker busy** means a live worker holds an unfinished, unexpired job lease. Short jobs can finish between checks.
2. When idle, run `docker compose -f compose.worker.yaml stop worker`. Leave the API running. After 90 seconds click **Check worker** and expect **Worker offline**.
3. Run `docker compose -f compose.worker.yaml start worker` and check again after startup. Expect **Worker online** or **Worker busy**.

The visible page refreshes every 30 seconds and on return to the tab. Automatic offline display can therefore take up to about two minutes. **No worker registered** means this workspace has no current pairing or its paired worker has never checked in. **Worker status unknown** means the page could not verify availability. Check API connectivity and sign-in before assuming an outage.

## Implementation

The authenticated dispatcher posts to `/internal/worker/heartbeat` on startup and every 30 seconds on a separate thread during OCR and idle polling. PostgreSQL timestamps the latest pulse per workspace and worker. Pulses never renew leases. The API derives worker identity from server configuration. No worker-supplied clock or activity claim is trusted.

`GET /api/v2/orgs/{org_id}/processing/availability` requires document read permission. It returns only a status, without worker identifiers, document contents or machine diagnostics. Expiry takes priority over any unfinished lease. This is a liveness check. [Block 4.5](PHASE_4_REVIEW_INTEGRATION.md) combines this status with per-document progress. Recovery remains in Block 4.6.
