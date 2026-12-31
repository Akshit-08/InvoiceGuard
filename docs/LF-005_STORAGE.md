# LF-005 | Private document storage

Use only fictional invoices and accounts in a dedicated development project. InvoiceGuard flags anomalies for human review. It does not determine fraud.

## Your existing Atlas project

Start in C:\Users\AKSHIT\InvoiceGuard. Keep LF-004B accounts, CA certificate, public settings and workspace. Stop the old API first. You do not need Docker to use hosted Supabase.

1. Open Supabase → Storage → New bucket. Name it **ledgerflow-documents**. Leave Public off. Set the file limit to 10 MB. Allow exactly `application/pdf`, `image/png`, `image/jpeg`. Do not grant browser roles any bucket access. Review existing storage.objects policies for broad access, including policies covering all buckets. The startup check verifies bucket settings only. [Storage access control](https://supabase.com/docs/guides/storage/security/access-control).
2. In Project Settings → API Keys create a dedicated backend secret key starting with `sb_secret_`. Save it privately. This is a privileged project key. Never put it in Vite, chat, Git, a shell command or browser storage. [Key handling](https://supabase.com/docs/guides/api/api-keys).
3. In PowerShell at the repository root run each line separately. Use the same environment as LF-004B. This checkout already has the dependencies. A fresh environment needs `python -m pip install -r backend/requirements-identity.txt uvicorn certifi` and [LF-004A](LF-004A_SUPABASE.md).

```powershell
$py = ".\.venv\lf001\source\.venv\Scripts\python.exe"
& $py -m scripts.ledgerflow_supabase upgrade
& $py -m scripts.ledgerflow_supabase serve-storage
```

Upgrade asks for the project reference and database owner password. It preserves enrollment and applies migrations through 0006_document_audit plus runtime grants. Stop on any error. Do not repeat setup or enroll. The storage server prompts for the secret key and then the restricted lf_runtime password. Supply the session pooler host if requested. The old serve command still supports sign-in and listing but leaves storage transfers disabled.

4. In a second terminal from the same root run `npm run dev:ledgerflow --workspace frontend`. Open http://localhost:5174/login. As the Atlas admin open Atlas Demo → Private documents. Upload a small fictional file such as data/samples/01_clean_low.pdf. Expect Verified · queued. Refresh, download and compare the file. A queued ID records work for a later worker. No OCR runs here.
5. Sign out and try the second account. Atlas must remain inaccessible. Never share bearer tokens, signed URLs or request logs. The local tests also attempt direct downloads with another organization's credentials.
6. If the browser closes after transfer, select **Finish upload** within 15 minutes. If no bytes arrived, select the file again and start a new transfer. This retries the whole file. Invalid or expired uploads cannot be downloaded. Correct the file and submit again.
7. Run `& $py -m scripts.ledgerflow_supabase cleanup` in the first terminal after stopping the server to remove abandoned files. This asks for privileged credentials and project confirmation. Only expired, never-finalized objects older than three hours past expiry qualify. Re-run if more than 100 qualify. See [optional hourly cleanup](FOUNDATION_CHECKS.md#optional-cleanup-process) for restricted maintenance. No scheduled process is running by default.

## How it works

- Admins and accountants reserve and read. Auditors read verified files only. Other roles have no document privileges. The API checks live memberships and PostgreSQL applies row-level policies. The database stores metadata, a SHA-256 digest, expiry and an eventual job ID. The bucket holds bytes under generated organization/document IDs. Names never determine paths.
- POST /api/v2/orgs/{org_id}/documents takes a UUID Idempotency-Key and name, size, mime and digest. A workspace has 20 slots including pending and retained files. Cleaned records release slots. The browser sends a single PUT directly to the signed path without the user's JWT or storage secret. [Supabase signed uploads](https://supabase.com/docs/reference/javascript/storage-from-createsigneduploadurl) can remain usable for two hours, even after membership changes. LedgerFlow limits finalization to 15 minutes and rechecks membership. A late write cannot be finalized. Cleanup waits beyond the provider window.
- POST /documents/{id}/finalize under the same workspace checks the actual bytes, type, size and digest. Limit 10,000,000 bytes, 10 PDF pages with bounded page dimensions or 16 MP single-frame images. A retry returns the same job ID with HTTP 202. GET /documents lists up to 50 recent records. GET /documents/{id}/download rechecks access and integrity and serves an attachment with caching disabled.
- The filesystem adapter is for isolated fixtures. Hosted HTTP calls use a server-only key. If configuration fails, check the project, allowed types, size and privacy. Do not make the bucket public to resolve an error.
- Before any real business use add isolated parsing without network or filesystem access, hard cross-platform resource and concurrency limits, malware scanning, durable dispatch and retries, access auditing, retention and scheduled cleanup. The current decoder subprocess has a stripped environment, timeout and Linux address-space limit. It is not a security sandbox. PDF checks inspect structure and page geometry only. Do not upload confidential data.

## Local database rehearsal

Docker Desktop ran Compose with a separate project and loopback port 55442. PostgreSQL 17.12 passed a transactional vector extension check and disposable database tests. See [LF-003](LF-003_POSTGRES.md) for repeatable setup. Do not point tests at the hosted project. The legacy suite regenerates samples, so run it in a disposable copy.
