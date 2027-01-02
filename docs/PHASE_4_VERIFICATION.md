# LedgerFlow Phase 4.8 | Local verification

InvoiceGuard flags anomalies for human review. It does not determine fraud.

The local Phase 4 workflow passed on 2 January 2027. The operator confirmed all four [demo checks](PHASE_4_DEMO.md) after the hosted recovery smoke checks. The tests below used synthetic invoices. The load and failure drills ran on disposable infrastructure. No changes to the paired workspace, migration or worker image are needed for this block.

## Evidence

| Check | Observed result |
|---|---|
| Interrupted claim | Stopped a separate Docker worker with zero grace after PostgreSQL committed the claim and before the API returned it. No result existed. Advanced the lease and retry timestamps only in the test database. A direct restricted sweep recovered the job while the test API returned 503. |
| Interrupted completion | Restarted the worker against the unavailable API, restored access and stopped it after the result committed but before acknowledgement. The job completed on attempt two. Subsequent starts preserved that result. |
| Delivery and quota | 18 accepted jobs, 19 attempts, 18 distinct completed jobs and 18 saved results. Two additional pending reservations filled the workspace limit of 20. The next reservation returned 429 QUOTA. No accepted jobs were lost. |
| Authorization | The other workspace could not read the job or event history. The [tenant suite](../backend/tests/integration/test_tenant_authorization.py) covers concurrent claims, cross-workspace evidence, audit access, stale submissions, revoked membership and replay permissions with PostgreSQL and a restricted runtime login. |
| Browser | The [Chrome walkthrough](../tools/ledgerflow-checks/workspace.spec.mjs) uses simulated services. It closes the tab after offline acceptance, explores the budget exception, reopens the workspace, checks the queued state and reaches review with one finalization. The [demo tests](../tools/ledgerflow-checks/demo.spec.mjs) block external and API traffic and check session isolation. |
| Regression | 221 backend tests, 31 frontend tests and three browser tests passed. The Docker rehearsal runs separately. The LedgerFlow production build, focused Oxlint and Ruff passed. Remote CI was not run. |

## Reproduce the Docker rehearsal

Use Docker Desktop with Linux containers and Python 3.11 from the repository root. The test worker reaches a loopback API using Docker Desktop's host.docker.internal. Native Linux bridge networking and independently hosted services were not tested. Do not expose an inbound API port to run this test.

For a fresh checkout, create the test environment and build the worker once. The first run may download wheels and images. If the current worker image and development environment already exist, skip these setup commands.

```powershell
py -3.11 -m venv .venv/phase4-test
$py = ".\.venv\phase4-test\Scripts\python.exe"
& $py -m pip install -r backend/requirements-api.txt "pymupdf>=1.24,<2" "pytest>=8,<9"
docker compose -f compose.worker.yaml build worker
```

Run the following with the test interpreter. On macOS with Docker Desktop use the equivalent virtual environment under bin/python.

```powershell
& $py -m scripts.verify_ledgerflow_phase4
```

The [runner](../scripts/verify_ledgerflow_phase4.py) starts an ephemeral pgvector PostgreSQL 17 container with a random password on loopback. The [rehearsal](../backend/tests/integration/phase4_rehearsal.py) creates a temporary role, offline JWT issuer, isolated file store, transient pairing, API process and unique Compose project. It uses the existing ledgerflow-worker:local image. Expect the crash checks, batch timings, a PHASE4 JSON summary and one passing test. The runner stops its containers on completion. A missing local image or blocked Docker Desktop loopback connection should be fixed before retrying. Never point this exercise at Supabase.

For normal development see [worker pairing](PHASE_4_WORKER.md), [recovery](PHASE_4_RECOVERY.md) and [independent demo setup](PHASE_4_DEMO.md). The API and worker must both be running for new uploads to finish. The static demo needs only its frontend server.

## Local performance

These timings predate the pool contention fix. The current rehearsal uses the same bounded pool as the API. The original configuration is recorded below.

Windows, AMD Ryzen 5 8645HS, 12 logical processors, base commit d71e077 with uncommitted Phase 4 changes. One Docker worker limited to two CPUs and 4 GiB, one concurrent job, one API database connection. Inputs were the 2,410-byte Atlas chair invoice and a 75,136-byte PNG rendered from it at 144 dpi. The test asserts OCR evidence for PNG files.

Cold means launching a new container from an existing image after upload. Warm keeps the dispatcher alive and includes idle polling. Each extraction starts a new child process. Upload timing starts before reservation and ends when the test observes the persisted result. It includes a local file copy and verification. It excludes browser rendering, hosted network latency and later human review. Queue time runs from job creation to attempt creation. Attempt duration includes transfer, extraction, preview generation and persistence. Timing uses nearest-rank percentiles and roughly 100 ms result polling. A single cold observation cannot establish a latency distribution.

The second run used Python 3.11.18. Seconds below are single observations for cold starts and p50 / p95 for batches. Throughput includes dispatch delays.

| Workload | Finalize | Queue | Upload to saved result | Documents/min |
|---|---:|---:|---:|---:|
| Cold PDF | 0.619 | 1.690 | 3.485 | — |
| Cold scan | 0.486 | 1.478 | 9.531 | — |
| Warm, four PDFs and one scan | 0.785 / 0.798 | 11.431 / 13.475 | 13.422 / 21.844 | 13.73 |
| Warm, five PDFs and five scans | 0.932 / 1.033 | 13.090 / 38.452 | 15.297 / 45.312 | 13.24 |

Worker launch to observed heartbeat took 1.719 s for the PDF and 1.531 s for the scan. Cold attempts took 1.163 s and 7.482 s respectively. In the ten-document batch the median PDF attempt took 1.007 s and the median scan attempt took 6.050 s including OCR. The first rehearsal's cold scan took 17.157 s from reservation to saved result, illustrating run-to-run variation. Keep concurrency at one until larger documents and memory under sustained load have been tested.

The [recorded measurements](phase4-local-results.json) include API startup through the first successful status response at 3.359 s. That request took 109 ms. Thirty warm status calls with 18 completed jobs measured 14 ms p50 and 20 ms p95. Peak Windows working set for the API process was 124,743,680 bytes (124.7 MB), below the 400 MB target for this sample. This excludes validation subprocesses, PostgreSQL and Docker. The first run measured the Windows launcher, so only the second run's API memory figure is used.

In 31 idle seconds the worker made two claim calls, one heartbeat and one recovery request. Each saved extraction and preview used about 97 KB of PostgreSQL column data on these fixtures, excluding indexes, row overhead, logs and original files.

## Capacity and hosting

The Supabase organization usage dashboard showed no exceeded allowance in the current cycle. Database usage was 6% and storage, cached egress and uncached egress were each under 1%. Dashboard values are rounded. Check the organization's Usage page before additional hosted tests. The [Supabase Free allowances](https://supabase.com/pricing) include 500 MB database, 1 GB file storage and 5 GB each of cached and uncached egress. The database holds extraction and previews. Private storage holds the original. The application's 20-document cap is separate from provider quotas. Reaching it calls for reviewing pending uploads and retention with the owner. Do not delete verified evidence to free a test slot.

[Railway Free](https://docs.railway.com/pricing/free-plan) lists 0.5 GB RAM per service. Worker requests trigger outbound database calls and can prevent service sleep. Do not assume idle hosting is free. [Vercel Hobby](https://vercel.com/docs/plans/hobby) lists 100 GB fast data transfer. Recheck eligibility and limits before deployment. No paid resources, public deployment or provider credentials were needed for the rehearsal.

No hosted cost per invoice, scoring latency, maximum-size memory envelope or production capacity was measured. Local tests incur no metered provider requests. Electricity and hardware costs were not measured. The system still depends on the laptop for live processing. Independent frontend hosting is needed for laptop-off demo access and an independently running API for laptop-off queue acceptance. Hosted wake-up time, cloud limits under load and remote CI remain separate release checks.
