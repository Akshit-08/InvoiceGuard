# LedgerFlow Phase 4.5 | Live invoice processing

InvoiceGuard flags anomalies for human review. It does not determine fraud.

## Start with an existing Block 4.4 installation

No migration, pairing or Docker rebuild is needed. Let any active processing finish. Restart the local API with Ctrl+C in its terminal and run the following from the repository root. Enter your existing credentials privately.

```powershell
& .\.venv\lf001\source\.venv\Scripts\python.exe -m scripts.ledgerflow_supabase serve-storage
```

Refresh [LedgerFlow](http://localhost:5174/login). If the frontend is stopped, start it in another terminal with `npm run dev:ledgerflow --workspace frontend`. Use the paired Atlas workspace and an accountant account to test both upload and review. Admin-only accounts can upload and monitor processing. New installations need the [worker](PHASE_4_WORKER.md) and [heartbeat setup](PHASE_4_HEARTBEAT.md).

## Verify with one fictional invoice

1. With the API running and worker idle, run `docker compose -f compose.worker.yaml stop worker`. After 90 seconds click **Check worker** under **Private documents**. Expect **Worker offline**.
2. Choose [atlas-INV-49.pdf](../data/samples/ledgerflow/atlas-INV-49.pdf) and click **Upload privately** once. Expect **Worker offline · Queued** after verification. Download remains available. The new invoice is disabled in **Invoice review → Open inbox**. Previously completed invoices still open with their saved evidence.
3. Reload the workspace or close the tab and return. Check that the same invoice is still queued. Pending uploads awaiting verification have a separate **Finish upload** action.
4. Run `docker compose -f compose.worker.yaml start worker`. Leave the inbox open. Within roughly a minute the entry should become **Ready for review** automatically. Short jobs can finish before a poll captures the intermediate stages. Open it and check source highlights. Do not upload the file again or submit a duplicate for approval.

## Behavior

The workspace polls `GET /api/v2/orgs/{org_id}/processing/status` with document read permission. The response includes worker availability and the latest job stage, attempt count, event timestamp and sanitized reason code for each verified document. The list and inbox share a single poll. The interval starts at two seconds during active processing, doubles to a maximum of 30 seconds when unchanged and resets on progress. Idle checks run every 30 seconds. Hidden tabs pause polling and returning to the page triggers a check.

A failed status request displays unknown availability and leaves the original document accessible when the API is reachable. A failed job displays an explanation under Private documents. Review requests use persisted evidence only. Missing results return 409 RESULT_UNAVAILABLE. Existing review revisions keep their human decision state. Offline means the worker heartbeat expired while the API is still accessible. [Block 4.6](PHASE_4_RECOVERY.md) handles abandoned attempts.
