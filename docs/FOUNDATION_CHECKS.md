# LedgerFlow | Review before LF-007

InvoiceGuard flags anomalies for human review. It does not determine fraud.

## What the blueprint actually commits to

The initial numbered backlog ends at LF-006. Its six completion checks are satisfied by the [baseline](LF-001_BASELINE.md), [reference fixtures](../data/samples/ledgerflow/README.md), migration rehearsal, two-organization tests and operator-confirmed hosted document and procurement workflows. The phase checklist adds work that the six ticket descriptions omit. The [last pushed CI run](https://github.com/Akshit-08/InvoiceGuard/actions/runs/52954009402) covers 96c2787, before this review.

| Check | Evidence and remaining work |
| --- | --- |
| Phase 0 baseline | The previous application is reachable at dc29f66. The baseline records import timings, memory, clean setup, dependencies, test results and known failures. The existing blueprint has the workflow diagram. |
| Reviewer discovery | 0 of 3–5 interviews. Use the [interview guide](REVIEWER_INTERVIEWS.md). Record anonymized findings before claiming external validation. |
| Phase 1 isolation | Tests cover identical identifiers across Atlas and Birch, missing context, revoked memberships, replay, upload verification and denied downloads. Audit CSV tests exercise a separate admin, auditor and outsider. |
| Phase 1 recovery | A read-only SQLite snapshot and local Postgres shadow import were rehearsed. The restored database advanced from 0005 to 0006. See the recovery limits below. |
| Phase 1 operations | Hourly expired-upload cleanup is opt-in. It requires a restricted database login, privileged storage access and a running process. Hosted automation is still disabled. |
| Phase 2 manual procurement | The operator verified vendor registration, submission, separate approval, allocation and partial deliveries. CSV mapping, preview, repeat-safe import and the structured policy editor remain in Phase 2. Suggested next item is CSV import. LF-007 has no assigned title in the blueprint. |
| Later work | Full organization preferences, onboarding by invitation, paginated reads, policy publication, budget consumption, correction, invoice matching, worker dispatch and pilot security checks remain open. Add the correction browser scenario when the editor exists. |

## Apply the follow-up to your Supabase development project

Stop the old API first. The new API checks for the audit table on startup. In PowerShell from the repository root run one line at a time.

```powershell
$py = ".\.venv\lf001\source\.venv\Scripts\python.exe"
& $py -m scripts.ledgerflow_supabase upgrade
& $py -m scripts.ledgerflow_supabase serve-storage
```

Confirm the existing development project and enter credentials privately at prompts. Expect `CSV import schema ready (0007_import_batches).` Keep the existing accounts, workspace and storage bucket. Do not repeat setup or enrollment. In a second terminal run `npm run dev:ledgerflow --workspace frontend`. Open Atlas at http://localhost:5174.

1. As administrator upload a new fictional invoice, wait for verification and download it.
2. Select **Download audit CSV**. Confirm document.reserved, document.verified and document.download_authorized reference the same document UUID. The last action means the API authorized a response. It cannot prove the browser saved the file.
3. Check earlier membership and procurement entries. Existing records use their original request keys. Document history starts with the new migration. Earlier downloads cannot be reconstructed. Free-text membership reasons are included, so keep them free of private data. Store exported CSVs privately.
4. As a buyer without admin or auditor roles, confirm the button is absent. As the unrelated user, confirm Atlas remains unavailable.

### Optional cleanup process

This is a deletion operation. Only use the dedicated fictional development project. To enable it, in another PowerShell window set the same $py variable. Run `& $py -m scripts.ledgerflow_supabase setup-cleanup` once with the project owner and choose a separate password for lf_cleanup. Run `& $py -m scripts.ledgerflow_supabase cleanup-watch` with the backend storage secret, confirmation and the maintenance password. Never put a storage key into a frontend or command argument.

The process checks immediately and then hourly. It deletes at most 100 unfinished objects per pass, more than three hours after reservation expiry. Completed documents are excluded. The database login can access only selected fields on expired unfinished rows, mark them cleaned and append cleanup records. The Supabase storage key is still privileged. Stop with Ctrl+C. No automatic startup, laptop-off execution or cloud scheduler has been enabled.

## Recovery drill and limitations

The original SQLite database was opened read-only. All 35 original upload paths were missing. Four rows had matching file hashes under synthetic data. The other 31 had no matching file in the searched folders. Three existing audit events reference missing legacy invoices. No second backup was reported. The local ignored .venv/rehearsal-* directory holds a SQLite snapshot, matching files and restored test copies. It is sensitive and local to this machine. Keep it out of Git and protect it before removing the environment.

The script copies the SQLite database with its backup API, checks integrity and reports foreign-key problems. It compares file bytes by SHA-256, rejects ambiguous two-decimal conversions, stages one explicitly assigned fixture and quarantines every legacy row without verified ownership. It uses stable per-organization identifiers, twice imports the same manifest, compares counts and INR totals, dumps a temporary local PostgreSQL database, restores into another, applies pending migrations and checks rows, document hashes and membership history. Scratch databases are removed. No source records are edited. The recovery proof covers a manifest and fixture, not a full migration of legacy business tables or a Supabase disaster-recovery test.

To repeat with the source frozen, start the isolated Docker Compose server from [LF-003](LF-003_POSTGRES.md). Set LEDGERFLOW_TEST_ADMIN_URL to the loopback lf_admin URL ending in /postgres. Run `python -m scripts.rehearse_ledgerflow --container ledgerflow-db-1` with the matching local container name. Use a private copy and consider free space. Each run creates a separate ignored backup directory. Do not deploy this tool against hosted business data.

## Development checks

- Use Python 3.11 and Node 24. From a clean checkout install the API dependencies with `python -m pip install -r backend/requirements-identity.txt fastapi==0.170.7 pydantic==2.14.4`. Use the full backend requirements for the legacy suite. Run legacy tests only in a disposable checkout.
- Run `python -m scripts.export_ledgerflow --check`. To accept an intentional change rerun without --check and review docs/ledgerflow.openapi.json.
- Run `npm ci`, then `npm ci --prefix tools/ledgerflow-checks`. In tools/ledgerflow-checks run `npx --no-install openapi-typescript ../../docs/ledgerflow.openapi.json -o ../../frontend/ledgerflow/contracts.d.ts --check`. Omit --check to regenerate. This tool uses a separate TypeScript 5 installation. The application stays on TypeScript 6. The generator reports maintenance-only status. Re-evaluate it before expanding generated contracts.
- In that tools directory run `npx --no-install playwright install chromium` then `npx --no-install playwright test --reporter=list`. Alternatively set LF_CHROME_CHANNEL to chrome for a local Chrome installation. The test intercepts API, sign-in and storage traffic using fictional inputs. It never needs live credentials.
- The new CI job checks fresh installs and contract drift on Linux, macOS and Windows and runs the browser test on Linux. Its hosted results remain unverified until pushed.
