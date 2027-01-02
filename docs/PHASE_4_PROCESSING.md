# LedgerFlow Phase 4.1 | Separate API and worker environments

InvoiceGuard flags anomalies for human review. It does not determine fraud.

Use fictional invoices only. This block changes no database tables or public routes. Existing full development environments can keep using the [Phase 3 walkthrough](PHASE_3_REVIEW.md) without a new migration. The [blueprint](LEDGERFLOW_BLUEPRINT.md#phase-4-delivery-blocks) tracks the later queue, Docker, availability and demo work.

## Local setup

Run from the repository root with Python 3.11. The two environments share the checkout. The smoke check uses the synthetic Atlas PDF and requires no database, credentials or hosted services.

### Windows PowerShell

```powershell
py -3.11 -m venv .venv/api
py -3.11 -m venv .venv/worker
$api = ".venv/api/Scripts/python.exe"
$env:LEDGERFLOW_WORKER_PYTHON = (Resolve-Path .venv/worker/Scripts/python.exe).Path
& $api -m pip install -r backend/requirements-api.txt
& $env:LEDGERFLOW_WORKER_PYTHON -m pip install -r backend/requirements-worker.txt
& $api -m scripts.check_ledgerflow_processing
```

### macOS and Linux

```bash
python3.11 -m venv .venv/api
python3.11 -m venv .venv/worker
export LEDGERFLOW_WORKER_PYTHON="$PWD/.venv/worker/bin/python"
.venv/api/bin/python -m pip install -r backend/requirements-api.txt
"$LEDGERFLOW_WORKER_PYTHON" -m pip install -r backend/requirements-worker.txt
.venv/api/bin/python -m scripts.check_ledgerflow_processing
```

Expect a pass for native PDF extraction, PNG preview, OCR and API imports. On an already configured Phase 3 development project, keep the variable set in the same terminal and run `& $api -m scripts.ledgerflow_supabase serve-storage` on Windows or `.venv/api/bin/python -m scripts.ledgerflow_supabase serve-storage` on macOS or Linux. In another terminal run `npm run dev:ledgerflow --workspace frontend`.

## Runtime boundary

The API verifies access, reads the private object and checks its digest. The original Block 4.1 adapter is retained for standalone tests. The current review router reads saved worker results. The default adapter starts a short-lived Python process with isolated imports, a limited environment, a 70-second timeout and document bytes on stdin. This is process separation, not a security sandbox. Only configure a trusted worker interpreter. If the variable is unset, the adapter uses the API interpreter, which requires the combined dependencies for extraction.

The worker handles PDF text, OCR fallback, normalized field evidence and page rendering. It has no database or storage credentials. The API checks the private `extraction.v1` result and removes the version before returning the existing review shape. Preview responses remain PNG. Upload validation retains Pillow and pypdf in the API environment. RapidFuzz remains there for procurement matching.

| Error | Action |
|---|---|
| 503 PROCESSOR_UNAVAILABLE | Check the interpreter path, worker installation and timeout. Restart the API after changing its environment. |
| 422 DECODER | Check the input format, page and document complexity. |
| 502 PROCESSOR_RESULT | Check that both processes use compatible code and a valid result format. |

Since [Block 4.5](PHASE_4_REVIEW_INTEGRATION.md), opening a new invoice and saving its first correction require persisted worker evidence. [Block 4.2](PHASE_4_QUEUE.md) adds the required database upgrade and persistent job records. No queue consumer or heartbeat runs in either block.
