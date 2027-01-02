# LedgerFlow Phase 4.3 | Local Docker worker

InvoiceGuard flags anomalies for human review. It does not determine fraud.

Use fictional documents only. One local worker processes the selected workspace, including its existing backlog, one invoice at a time. The API must be running and able to reach Supabase. Docker Desktop can restart the worker when it starts. The local API still needs a separate launch.

## Windows setup

Start Docker Desktop. Stop the development API and take a restorable snapshot of the development database. From the repository root run each command separately. Stop on any error.

```powershell
$py = ".\.venv\lf001\source\.venv\Scripts\python.exe"
& $py -m scripts.ledgerflow_supabase upgrade --pair-worker
& $py -m scripts.ledgerflow_supabase serve-storage
```

1. Confirm the existing project and enter the owner password privately. Expect `Recovery schema ready (0013_recovery).` Select the number next to Atlas Demo or another intended fictional workspace. A blank selection skips pairing.
2. Pairing creates `.venv/ledgerflow-worker.json` with a random worker secret. Keep it private. Repeated upgrades without the flag preserve pairing. To pair separately use `& $py -m scripts.ledgerflow_worker WORKSPACE_UUID` with the actual UUID.
3. For serving, enter the existing storage secret and restricted runtime password. Check the printed workspace ID and leave this terminal running. Without a pairing file the internal worker routes remain disabled.

In a second terminal, use the local image if already built from this checkout.

```powershell
docker compose -f compose.worker.yaml up -d --no-build --pull never
docker compose -f compose.worker.yaml logs -f worker
```

On a clean checkout or after worker code changes, build first with `docker compose -f compose.worker.yaml build worker`. The Dockerfile uses Python 3.11, a pinned Linux package list and headless OpenCV. It excludes the local configuration and all invoices from the image. The container runs without published ports, with a read-only root filesystem, two CPUs and a 4 GiB memory limit.

Press Ctrl+C to stop following logs. To stop the worker itself, run `docker compose -f compose.worker.yaml stop worker`. Let an active invoice finish before stopping the API. Use `docker compose -f compose.worker.yaml start worker` to resume. To rotate the pairing, stop both services, remove the old pairing file, pair again and recreate the container with `up -d --force-recreate`.

## Verification

Run `npm run dev:ledgerflow --workspace frontend` in a separate terminal. Open [LedgerFlow](http://localhost:5174/login) as an accountant or admin and select the paired workspace. Find **Private documents** below procurement using Ctrl+F. Under **Choose a sample invoice**, select [atlas-INV-49.pdf](../data/samples/ledgerflow/atlas-INV-49.pdf) for Atlas and click **Upload privately**. A fresh upload creates a new job even if the same file was used earlier. **Verified** confirms upload verification. Wait for **Ready for review** before opening the new invoice.

1. The container logs `Processing complete.` for each successful job. Empty polls produce no invoice logs. An idle poll may take up to 30 seconds.
2. Run the following read-only query in the Supabase SQL editor. Successful jobs should have one attempt and one saved result. Other workspaces remain queued. Pending outbox counts now decrease.

```sql
SELECT o.name, j.status, j.attempt_count, count(*) AS jobs,
       count(r.job_id) AS saved_results
FROM ledgerflow.jobs j
JOIN ledgerflow.organizations o ON o.id = j.organization_id
LEFT JOIN ledgerflow.job_results r
  ON r.organization_id = j.organization_id AND r.job_id = j.id
GROUP BY o.name, j.organization_id, j.status, j.attempt_count
ORDER BY o.name, j.status;
```

3. Stop the worker and keep the API running. As an accountant or auditor, reopen a completed invoice and check that highlights and page previews still load. Existing confirmed review revisions take precedence. [Block 4.5](PHASE_4_REVIEW_INTEGRATION.md) displays processing status in the list and inbox. New invoices require a saved result before review.

## Operating limits

The worker connects outbound to `host.docker.internal:8001` on Docker Desktop. For a remote API set `LEDGERFLOW_API_URL` to a trusted HTTPS origin and securely provision the matching pairing on that server. Keep the Supabase credentials on the API side. The worker receives source bytes through an authenticated per-attempt request. Its child process checks the file again and extracts fields or runs OCR under an 85-second timeout. Lease duration is 120 seconds, renewed before processing and submission. The result request has a 40 MiB limit. PostgreSQL stores field evidence and PNG pages, so monitor storage usage.

If the worker reports an unavailable request, check the API terminal, workspace pairing and connectivity. A missing or changed file, a decoding failure, timeout or invalid result can mark an attempt failed. See [Block 4.6](PHASE_4_RECOVERY.md) for automatic recovery and replay. Do not edit leases or reset jobs by hand. A downgrade refuses to discard attempts.

## macOS and Linux

Use the [API environment instructions](PHASE_4_PROCESSING.md). Substitute `.venv/api/bin/python` for the Windows Python command. Docker Desktop on macOS uses the same Compose file. On native Linux set `export LEDGERFLOW_LOCAL_UID="$(id -u)"` as a non-root user, then use `docker compose -f compose.worker.yaml -f compose.worker.linux.yaml up -d --build`. The override uses host networking to reach the loopback API and runs as the pairing file owner.
