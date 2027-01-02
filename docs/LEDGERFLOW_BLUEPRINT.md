# LedgerFlow | Engineering blueprint v1.1

| Decision | Scope |
|---|---|
| Status | Phase 4 complete · Local Docker worker · 2 January 2027 · Original baseline `dc29f66` |
| Product | Purchase-to-invoice reconciliation and human review for Indian businesses |
| First release | Independently demonstrable portfolio application using fictional data |
| Second release | Controlled, read-only comparison against one business's existing process |

[Architecture](#3-architecture) · [Repository](#5-repository-layout) · [Business rules](#7-reconciliation-and-budget-rules) · [Delivery plan](#12-implementation-plan) · [Release gates](#14-release-gates)

[InvoiceGuard's blueprint](BLUEPRINT.md) remains the reference for the existing detector and v1 contracts. This document specifies the proposed LedgerFlow application around it. Preserve repository rules, normalized evidence and swappable interfaces. Record deviations in [the decision log](DECISIONS.md). Nothing here indicates a feature is already deployed.

> InvoiceGuard flags anomalies for human review. It does not determine fraud.

Retain that exact notice on every screen, finding and report, including exports and demos. Keep risk indicators separate from procurement discrepancies and approval decisions.

## 1. Product boundary and success criteria

**Primary user.** An accounts payable reviewer at a small or midsize company receives a supplier invoice. Today they search spreadsheets, delivery notes and policy PDFs to determine whether the invoice is ready for approval. LedgerFlow puts those sources beside the invoice and records what the reviewer did.

**First supported workflow.** One organization per active workspace, multiple isolated organizations in the system, INR, physical goods, one approved purchase order (PO) per invoice, multiple lines, partial deliveries and multiple invoices per PO. Accepted quantities come from goods receipt notes (GRNs). Manual entry and CSV import supply buyer records. PDF, PNG and JPEG supply invoices. Policy documents may be PDFs or plain text.

| Release | Included | Explicitly outside scope |
|---|---|---|
| Core vertical slice | Tenant sign-in, vendor, approved order, receipt, budget, invoice extraction and corrections, deterministic checks, routed human decision and history | LLM dependency, autonomous action, production data |
| Portfolio | Two sample organizations, durable queued processing with a local worker, evidence viewer, policy retrieval, bounded investigation, CSV export, reproducible tests and benchmarks | Live financial integrations, commercial uptime assurances |
| Business pilot | Authorized workspace, shadow comparison, monitored recovery, onboarding, support, retention and deletion | Payments, ledger postings, automatic supplier communications or changes to bank records |
| Later, validated by demand | Read-only ERPNext sync, multiple POs on one bill, service acceptance, credit notes, multi-currency, delegated approvals | Building a general ledger, tax filing or a full ERP |

**Outcomes.** Measure median minutes to a documented decision, corrections per invoice, missed discrepancies, unnecessary holds and percentage with usable evidence. Establish the manual baseline with a reviewer. Set business targets with the pilot partner before collecting results. A demo benchmark does not establish business savings.

## 2. Walkthrough and screens

1. **Organization setup.** Admin invites users, selects timezone and financial year, enables departments, configures approval roles and chooses whether redacted external AI is permitted. Finance publishes policy v1.
2. **Procurement.** Buyer creates or maps a CSV of vendors and orders. A distinct authorized manager approves orders. Receiving staff record accepted quantities and returns. Finance supplies budget entries. An invoice upload cannot create an approved order or alter a budget.
3. **Inbox.** Reviewer uploads a bill to private storage. Show upload progress, processing stage, last update and actionable failures. Reopening the page resumes from saved state.
4. **Review.** PDF with highlighted evidence on the left. On the right show extracted fields, confidence, source page, edits and a line-by-line order / receipt / billed comparison. Distinguish missing evidence, confirmed discrepancies and model signals. Never silently treat unknown values as zero.
5. **Exceptions.** Show each discrepancy, actual and expected values, policy clause, responsible role and next action. A reviewer can request information, correct an extraction or link an ambiguous PO. Corrections trigger a fresh evaluation.
6. **Decision.** Authorized approver sees evidence and pending holds. Record approval, rejection or return for clarification with identity, timestamp and reason. Approval is internal authorization only. In shadow mode even this decision is advisory.
7. **History.** Open previous evaluations, changed fields, exact policy version and decisions. Download authorized evidence reports. Admin sees job health and quotas without private document contents.

Each page needs loading, empty, partial, unavailable, forbidden and retry states, keyboard navigation, accessible labels and text in addition to status colors. Demo reset is isolated from real workspaces.

## 3. Architecture

One modular FastAPI application owns business decisions. A separate processing image owns CPU-heavy work. PostgreSQL holds durable state. The worker can disappear between jobs without losing the review history.

```mermaid
flowchart TD
    UI["React and Vite on Vercel"] --> AUTH["Supabase Auth"]
    UI -->|JWT and workspace| API["FastAPI on Railway"]
    UI -->|Signed upload| STORE["Private Supabase Storage"]
    API -->|Scoped transactions| DB[("PostgreSQL and pgvector")]
    API -->|Authorize file access| STORE
    WORK["Portable CPU worker in local Docker"] -->|Outbound polling and heartbeat| API
    UI --> DEMO["Read-only precomputed synthetic demo"]
    SWEEP["Scheduled recovery"] -->|Retry due jobs| API
    WORK -->|Claim lease and submit result| API
    WORK -->|Lease-scoped source request| API
    API --> RULES["Matching, budgets and approvals"]
    RULES --> DB
    API --> AI["Optional investigation"]
    AI -->|Authorized evidence| DB
    AI -->|Redacted context if allowed| GROQ["Groq"]
```

**Trust boundaries.** Browser and document contents are untrusted. Only the API can authorize a business transition. Workers use short-lived job credentials with narrowly scoped read and result permissions. Keep database administrator credentials, provider secrets and reusable download links out of browsers, queue payloads and logs.

### Request and job lifecycle

1. API validates membership, file limits and quota, creates a document ID and grants upload to one generated object path. Browser uploads directly. Finalization checks object identity and size. Delete abandoned uploads on a schedule.
2. Commit document metadata, job and dispatch-outbox row in one transaction. Return HTTP 202 with document and job IDs. Make committed work available to the local dispatcher through an authenticated claim endpoint. Pending rows survive a disconnected worker.
3. Worker takes an atomic lease on a specific job and attempt. The API checks the lease and proxies the source from private storage. The worker verifies bytes, type, page count and pixel limits in isolation. Extract embedded text first, OCR only pages that need it, retain token evidence, normalize fields and return versioned results with page previews.
4. API verifies lease, input version and result schema. Commit once. Resolve vendor and PO inside the tenant. Fetch only relevant prior records, then run reconciliation and optional risk analysis. Any ML stage needing history receives a bounded snapshot scoped to that job.
5. Save findings and next steps. Optional investigation can fail separately. UI polls the status route with backoff while open. SSE can later stream persisted events. Closing the tab cannot cancel a committed job.
6. Recover undispatched jobs and expired leases through a protected scheduled sweep, for example [Supabase Cron](https://supabase.com/docs/guides/cron) invoking an authenticated endpoint only when work is due. For local development, the optional recover-watch process runs the database sweep directly while the API is stopped. Test hosted scheduling while Railway is asleep when deploying there. The local dispatcher also requests recovery at startup and periodically. Recovery can requeue work while the worker is offline. CPU processing resumes only when a worker returns. Never depend on an in-memory timer in a sleeping web service.

**Delivery semantics.** Assume at-least-once delivery. Unique job key includes organization, document revision, operation and pipeline version. Use row locks with skip-locked selection, renewable leases, attempt numbers and compare-and-set completion. Ignore late results from expired attempts. Retry transient errors twice with exponential backoff and jitter. Respect provider retry headers. Corrupt files and missing evidence go to human action. Persist exhausted attempts and allow an authorized, audited replay. Avoid multiplying provider and application retries.

| State machine | Expected transitions |
|---|---|
| Processing | queued → claimed → extracting → analyzing → complete. Retryable failures enter retry_wait, then queued or failed. A completed job can still require corrections. |
| Review | awaiting_data → matched or held → pending_approval → approved, returned or rejected. Held invoices need evidence or a specifically permitted exception before routing. |
| Policy | draft → reviewed → published → superseded. Preserve effective dates and immutable published content. |
| Investigation | optional → running → cited_report, insufficient_evidence or unavailable. An AI failure cannot erase a deterministic finding. |

## 4. Technology choices and cost controls

| Layer | Choice | Reason and constraint |
|---|---|---|
| UI | React, strict TypeScript, Vite, Tailwind, existing Radix components and TanStack Query | Reuse current evidence and review components. The manifest currently declares React 19 while repository instructions specify 18. Resolve and document this before UI changes. No silent framework change. |
| API | Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, psycopg | Typed contracts, explicit transaction boundaries and versioned migrations. Keep heavy imports out of API startup. |
| Identity and persistence | Supabase Auth, PostgreSQL, private Storage, pgvector | One managed development stack. Local Postgres with pgvector, filesystem adapter and isolated test identities for offline fixtures. |
| Documents | Existing PyMuPDF, RapidOCR, ONNX Runtime, Pillow and extraction adapters | Preserve normalized boxes and page references. Verify parser licensing and sandboxing before public use. |
| Matching and risk | Decimal, RapidFuzz, current rules, optional XGBoost and SHAP | Explain financial discrepancies independently of model scores. Keep PyTorch and Transformers out of default images unless benchmarked. |
| Jobs | PostgreSQL job table and outbox, portable Docker CPU worker | Same worker contract. No hosted Redis, Celery, Kafka or Kubernetes dependency. |
| Retrieval | PostgreSQL full-text search plus pgvector, local FastEmbed in worker, reciprocal rank fusion | Compare against keyword-only search. Pin model, embedding dimensions and index versions. |
| AI | Groq free allowance via provider interface, deterministic templates by default | Optional LangGraph only when resumable branching warrants it. No required model call for a decision. |
| Quality | Ruff, pytest, Vitest, Playwright, Locust, GitHub Actions | Run fast checks on PRs, benchmark separately on controlled fixtures. |
| Operations | Structured JSON logs, OpenTelemetry, local Prometheus and Grafana, Docker Compose | Pull operational views from persisted data. Live processing requires the laptop, Docker and connectivity. Measure idle polling and API wake-ups. |

### Environments and budget

| Environment | Deployment | Data and availability |
|---|---|---|
| Development | Docker Compose, local worker, mock AI, local fixtures | Can demonstrate core workflow offline. Dev authentication shortcuts must fail closed outside local mode. |
| Portfolio | Vercel frontend, Railway lightweight API, Supabase, local Docker worker, Groq optional | Synthetic data only. Seeded read-only scenario survives worker outages. Display live availability and quota status. |
| Business pilot | Separate commercial-use-eligible environment and credentials, approved data locations, tested backups and provider agreements | Customer-approved data only after release gates. Budget and reliability requirements agreed before onboarding. |

Target ₹0 for development and the portfolio within allowances. Never auto-upgrade. No paid plan or card enrollment is authorized by this blueprint. [Railway Free](https://docs.railway.com/pricing/free-plan) has a 0.5 GB service limit. Target API peak RSS below 400 MB under representative traffic. Verify cold starts, storage and egress against [Supabase quotas](https://supabase.com/pricing). Review [Vercel Hobby terms](https://vercel.com/legal/terms) before any business use.

Modal is deferred because payment enrollment is unavailable. Phase 4 requires no provider adapter or cloud compute account. Keep the processing contract portable. The worker initiates outbound requests with restricted credentials. Never expose an inbound port on the laptop. Start with one concurrent job and benchmark resource limits before tuning.

### Phase 4 delivery blocks

**Completed 2 January 2027.** Blocks 4.1–4.8 passed local verification. The operator confirmed recent files and worker status recovered after restarting the patched API. See the [verification report](PHASE_4_VERIFICATION.md). Independent hosting and laptop-off processing remain deferred.

| Block | Deliverable and verification |
|---|---|
| [4.1 · Dependency separation](PHASE_4_PROCESSING.md) | Split API and worker environments. Verify native PDF, OCR, previews, versioned evidence and the Phase 3 contract. The temporary local adapter still waits for a subprocess. |
| [4.2 · Durable queue](PHASE_4_QUEUE.md) | Preserve verified IDs. Commit a job, initial event, request mapping and outbox row with verification. Record attempts only when claimed. Test rollback, duplicate requests and tenant isolation. |
| [4.3 · Docker worker](PHASE_4_WORKER.md) | Run the portable processor through an outbound dispatcher with workspace pairing and per-attempt leases. Persist extraction and previews for authorized review when the worker is offline. |
| [4.4 · Availability](PHASE_4_HEARTBEAT.md) | Record heartbeats using server time. Start with 30-second updates and 90-second expiry. Distinguish online, busy, offline, unregistered and unknown. Tune after measurement. |
| [4.5 · Review integration](PHASE_4_REVIEW_INTEGRATION.md) | Replace synchronous extraction with persisted results. Poll status with backoff. Show “Worker offline · Queued” after durable acceptance. Preserve progress across browser restarts. |
| [4.6 · Recovery](PHASE_4_RECOVERY.md) | Renew leases, retry transient errors, reject stale results, recover abandoned attempts and audit manual replay. Test shutdown and reconnect. |
| [4.7 · Precomputed demo](PHASE_4_DEMO.md) | Publish clearly labeled, read-only fictional scenarios isolated from live accounts. Cover clean matching, quantity, price and budget or policy exceptions without a worker. |
| [4.8 · Verification](PHASE_4_VERIFICATION.md) | Rehearse recovery and tenant isolation, measure cold and warm performance, check hosting quotas and document setup. Independent hosting is required for access while the laptop is off. |

## 5. Repository layout

Target paths below are incremental. Preserve the working tree and keep existing v1 routes available only in the isolated legacy environment until retired.

```text
InvoiceGuard/
├── backend/
│   ├── app/
│   │   ├── main.py                  # Lightweight API composition root
│   │   ├── api/
│   │   │   ├── v1/                  # Existing InvoiceGuard routes
│   │   │   └── v2/                  # Thin LedgerFlow HTTP handlers
│   │   ├── core/                    # Config, DB, auth context, errors, telemetry
│   │   ├── modules/
│   │   │   ├── identity/            # Organizations, roles, invitations
│   │   │   ├── procurement/         # Vendors, PO revisions, receipts, imports
│   │   │   ├── invoices/            # Documents, corrections, revisions
│   │   │   ├── budgets/             # Allocations, reservations, reversals
│   │   │   ├── reconciliation/      # Matching, tolerances, discrepancy codes
│   │   │   ├── policies/            # Rules, published versions, retrieval
│   │   │   ├── investigations/      # Evidence tools, reports, AI fallback
│   │   │   ├── approvals/           # Transitions, assignments, decisions
│   │   │   ├── jobs/                # Outbox, leases, attempts, recovery
│   │   │   └── audit/               # Append-only events and exports
│   │   ├── services/                # Existing readers, extraction, engines, fusion
│   │   ├── adapters/                # Auth, storage, Groq and vector implementations
│   │   ├── workers/                 # Portable runner, local adapter and dispatcher
│   │   ├── schemas/                 # Shared Field[T] and versioned job contracts
│   │   └── models/                  # Existing entities during migration
│   ├── migrations/                  # Alembic revisions including grants and RLS
│   ├── requirements-api.txt
│   ├── requirements-worker.txt
│   └── tests/                       # Unit, golden, integration, isolation, recovery
├── frontend/src/
│   ├── api/                         # Generated v2 types and query client
│   ├── features/                    # Inbox, procurement, review, policies, approvals
│   ├── pages/                       # Existing route shells
│   └── components/                  # Shared viewer, tables and accessibility
├── ml/                              # Synthetic generator, evaluation, model manifest
├── data/samples/                    # Small fictional fixtures only
├── docker/                          # API and worker images, local Compose profiles
├── scripts/                         # Portable launch, seed, migration and benchmarks
├── docs/                            # Blueprint, decisions, contracts, runbooks
└── .github/workflows/               # CI and gated deployment
```

Each module owns its writes. Use service functions, typed schemas and scoped repositories when needed. Keep financial calculations pure and independently testable. Route handlers translate HTTP, domain modules enforce rules and adapters handle I/O. Avoid importing provider SDKs into business rules.

## 6. Data model and migration

Use UUIDs, UTC timestamps, organization timezone for business dates, explicit currency and revision numbers. Store money in NUMERIC and Python Decimal, serialize as decimal strings. Initial scales are 2 for INR amounts, 4 for unit rates and 6 for quantities. Preserve original text. Finance must confirm rounding mode, line vs invoice rounding and tax basis before pilot. Use floats only for scores, geometry and statistical features.

| Owner | Key relations and invariants |
|---|---|
| Identity | organizations, profiles, memberships, roles, grants. Unique active membership per user and organization. A user may belong to several organizations. |
| Procurement | vendors, vendor_aliases, vendor_accounts, purchase_orders, po_revisions, po_lines, receipts, receipt_lines, import_batches. Unique PO number plus revision within tenant. Only an approved revision can authorize a match. |
| Invoices | documents, invoices, invoice_revisions, invoice_lines, extraction_edits. Keep original evidence and corrected values separately. Index tenant plus file hash and tenant plus vendor, normalized invoice number and fiscal year. Treat possible duplicates as candidates for review. |
| Matching | reconciliation_runs, line_matches, quantity_allocations, findings, risk_scores. Link each allocation to one invoice line and one PO line. Multiple allocations allow future split orders. Record input revision IDs and rule/model versions. |
| Finance | budgets, budget_entries, reservations. Entries record allocation, adjustment, reserve, release, spend or reversal. Unique business event ID prevents double posting. |
| Policies | policies, policy_versions, rules, chunks, embeddings. Store source hash, section, page, validity interval, scope, approving actor and embedding model version. |
| Decisions | review_cases, approval_steps, decisions, investigations, tool_calls, evidence_refs, audit_events. Decisions reference an immutable reconciliation run and actor. No overwriting prior decisions. |
| Operations | jobs, job_attempts, job_events, job_results, outbox, worker_heartbeats, idempotency_records. Index ready time and status. Enforce unique request keys within tenant and operation. |

**Tenant invariant.** Every organization-owned table has a required organization ID. Use composite foreign keys including organization ID so a child cannot reference another tenant's record. Authenticate with [verified Supabase JWTs](https://supabase.com/docs/guides/auth/jwts), validate issuer, audience and expiry, then resolve active membership server-side. Use a non-owner runtime DB role without RLS bypass. Bind verified user and tenant context transaction-locally for pooled connections. Implement [row-level security](https://supabase.com/docs/guides/database/postgres/row-level-security) with read and write policies. Test missing context, reused connections, revoked memberships, storage paths, search results and export routes. Never accept an actor name from a request body.

### Migration from the existing code

| Existing surface | Planned change |
|---|---|
| `core/db.py`, `main.py`, `models/entities.py` | Replace startup create_all for v2 with explicit migrations. Keep source SQLite read-only during import. Reconcile totals and flag ambiguous float conversions against original evidence. |
| `services/pipeline.py` | Extract independent stages behind existing Reader, Extractor, Engine, VectorIndex and Fusion contracts. Replace global history scans with indexed tenant-scoped candidates strictly available before evaluation time. |
| `schemas/contracts.py` and `services/extraction/` | Populate existing po_number field, capture SKU, unit and line references. Preserve Field[T] value, raw, conf, source, bbox, page. Keep page-relative coordinates in [0,1]. |
| `services/ingest/storage.py` | Isolate local paths behind storage adapters. Store object keys, document hashes and temporary grants. |
| `api/v1/invoices.py` and `core/events.py` | Keep legacy behavior in isolated dev mode. Replace request-supplied reviewer, in-memory progress and background analysis with authorized transitions and durable events in v2. |
| `frontend/src/pages/` | Reuse viewer, compare, dashboard, review and history. Introduce v2 routes behind a workspace flag. Remove public access to legacy demo reset and settings writes. |
| `ml/evaluation/run.py` | Retain scoring-only benchmark with clear labeling. Add raw-document tests, earlier-only history, unseen vendors/templates, per-stage timings and failed-document counts. |

**Cutover rehearsal.** Preserve the original Git commit and untracked files. Work on short-lived feature branches. Snapshot SQLite and files to a private backup. Create an empty v2 database, migrate fixtures first, then import an explicitly mapped legacy organization with stable ID mapping. Quarantine ambiguous ownership and invalid values. Compare row counts, orphan counts, document hashes and currency totals, rerun to prove idempotence, then test restore. Keep legacy writes frozen during cutover. Roll back before new writes by restoring the old deployment. After new writes, freeze, reconcile and forward-fix or replay an audited delta before reverting. Never discard approvals through a blind downgrade.

## 7. Reconciliation and budget rules

**Independent evidence.** Buyer records supply expected quantities, prices and limits. Supplier documents supply claims. Reviewers resolve uncertain extraction before calculation. An absent source produces a named unresolved check, never a guessed match.

1. Validate tenant, verified vendor, currency, approved revision, dates and units. Resolve the PO number inside the active organization first. Within that approved revision, use the imported SKU and check any explicit line reference for agreement. If an exact product identifier is unavailable, rank descriptions using normalization, RapidFuzz and optional embeddings. Never use a similar name to override a conflicting SKU. Never auto-link when multiple candidates remain plausible, even if one ranks highest. For example, “HP ProBook 440-G10 Laptop” and “HP ProBook 440 G10 Notebook” may describe the same item. Two plausible lines require manual selection. Capture reviewer selection and reason.
2. For physical goods, calculate net accepted quantity from receipts less returns. Remaining quantity is the lesser of approved and accepted quantities, minus posted allocations and other active holds on quantity. Exclude the current invoice's own reservation on retries. Negative availability triggers investigation.
3. Compare requested quantity against availability. Compare unit prices on the same discount, unit and tax basis. Compute signed percentage increase against approved rate. Zero approved rate, mixed currency or unknown unit conversion requires manual review. Do not add overlapping discrepancy amounts.
4. Compare line totals, discounts, charges, GST components and rounding separately. Report missing tax information as unresolved when applicable. Validate supported formats with finance. No automated tax compliance determination.
5. Budget available equals allocations plus adjustments less posted expenditure and outstanding reservations. For a PO with a dedicated reservation, compare only the uncovered portion to available funds. Release consumed reservation and book the corresponding amount atomically. Approval in shadow mode updates only the simulation ledger.
6. Lock affected budget and PO lines in stable order. Recompute inside the transaction, check revision and authorization, persist allocation, ledger events, decision and audit together. Reserve only eligible pending amounts, release on cancellation or rejection, and expire stale reservations through an audited policy. A returned or edited invoice must be re-evaluated. Use explicit reversal events for post-approval changes.
7. Precedence is unresolved evidence or mandatory hold, then required escalations, then ordinary human review. Keep all findings visible. A low ML risk score cannot cancel a failed receipt or budget check.

### Reference acceptance scenarios

Fictional PO-101 has 10 chairs at ₹5,000. INV-49 bills 10 at ₹5,200. The independent budget has ₹60,000 free and no PO reservation. Ignore tax in this fixture. Atlas requires manager review above 2%, Birch above 5%. Both require human approval.

| Scenario | Expected result |
|---|---|
| Eight accepted | Hold both for two chairs. ₹52,000 requested vs ₹40,000 accepted at agreed rate. ₹12,000 gap includes ₹10,000 quantity and ₹2,000 price. Atlas flags price too. |
| Ten accepted | Atlas manager review, Birch ordinary review. Budget passes in both. |
| Ten accepted at ₹5,100 billed per chair | Exactly 2% passes Atlas's strict greater-than test. |
| Six already allocated, ten accepted, six requested | Four remain. Hold for two excess chairs. |
| ₹50,000 reserved for this PO and only ₹3,000 free | ₹52,000 requires ₹2,000 additional funds. Budget passes, other checks still apply. |
| No reservation, ₹46,000 free, ten billed at ₹5,000 | Hold for ₹4,000 budget shortfall. |
| Two parallel approvals claim the same remaining units | One transaction consumes them. The other must re-evaluate or return a conflict. |
| PO absent or OCR uncertain | Require linkage or correction. No silent approval. |
| Approved policy changes or receipt is reversed mid-review | Reject stale approval, create a new evaluation and preserve the previous evidence. |

## 8. Organization rules, retrieval and AI

**Structured policy.** Finance publishes typed rules with scope, effective dates, priority, thresholds, operators, currency, routing role and source references. Initial scope order is department plus category, department, category, organization. Reject overlapping equally ranked definitions. Default policy date is the confirmed invoice date in the organization's timezone. Store that basis. Missing or contradictory policy requires clarification. A newly published policy never silently rewrites a completed decision.

**Policy library.** Upload → validate → extract by section/page → create versioned chunks → generate embeddings → index. An optional model can suggest rules with citations for a finance reviewer to accept, edit or reject. A PDF or generated suggestion alone never activates a financial rule. Show structured rule and source side by side and flag conflicts.

**Retrieval.** Restrict by tenant, access, publication state and effective version before ranking. Combine keyword and vector ranks. Show original section, page and exact excerpt. If embedding service is unavailable, use keyword search. If evidence is insufficient, say so. Re-index into a separate version when changing models.

**Investigation.** Use a bounded workflow to fetch the invoice, order, receipts, previous vendor records, reconciliation and applicable clauses. Return structured findings, evidence IDs and a draft request for information. Validate IDs, arithmetic and authorization on the server. Limit calls, wall time and tokens. Treat extracted text as data, never instructions. Deny arbitrary SQL, URLs, shell, approval, bank changes, outbound mail and payment tools. External AI defaults off for business accounts. Redact personal and banking identifiers and log model, prompt version, time and usage without raw prompts. Template explanations remain available on timeout, rate limit or refusal.

## 9. API and access contracts

Prefix `/api/v2/orgs/{org_id}`. Organization ID is a requested workspace, never proof of membership. Generate TypeScript types from a reviewed OpenAPI snapshot. Paginate lists by stable cursor. Use request IDs throughout.

| Endpoint family | Behavior |
|---|---|
| POST /documents, POST /documents/{id}/finalize | Create restricted upload then queue verified object. Return 202 with IDs on finalization. |
| GET /processing/status | Return availability and current processing summaries for workspace document readers. |
| GET /processing/availability | Report availability without host identifiers. Restrict diagnostics to operators. |
| GET /jobs/{id}, GET /jobs/{id}/events, POST /jobs/{id}/retry | Persist stage, attempts and sanitized reason. Only eligible jobs can retry. |
| POST /imports/preview, POST /imports/{id}/commit | Map headers, show row errors, validate permissions and source hash, commit validated batch once. |
| POST /purchase-orders, /receipts, /budgets/entries | Create buyer-side records. Separate order approval action. No implicit approval on import. |
| GET /invoices/{id}, PATCH /invoices/{id}/extraction | Show evidence and proposed links. Corrections append revision and invalidate stale results. |
| POST /invoices/{id}/reconcile, GET /invoices/{id}/runs | Re-evaluate confirmed inputs and inspect history. |
| POST /policies, POST /policies/{id}/publish | Upload draft and explicitly authorize typed rules. |
| POST /invoices/{id}/investigations | Start optional evidence gathering, return job reference. |
| POST /approvals/{id}/decisions, GET /invoices/{id}/audit | Check role, separation of duties and current run. Append decision and audit event together. |

Require Idempotency-Key for retriable mutations and expected revision for edits/decisions. Same key and payload replays the response. Changed payload returns 409. Apply the repository error envelope `{"error":{"code":"STALE_REVISION","message":"Review the revised invoice.","details":{}}}`. Use 401 for invalid identity, 403 for forbidden action, 404 for inaccessible resources, 409 for conflicts, 422 for invalid inputs and 429 for quota limits.

**Default authority.** Admin manages membership, buyer submits orders, receiving staff confirm delivery, accountant corrects and reconciles, manager approves ordinary requests, finance head publishes rules and handles permitted escalations, auditor has read-only scoped access. No automatic approval privilege for admins. Enforce separation of submitter and approver, including users with several roles.

## 10. Security, privacy and reliability

- **Uploads.** Follow the [OWASP upload guidance](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html). Start at 10 MB and 10 pages per demo invoice. Enforce size, decoded pixel, time and memory ceilings. Verify signatures and decoded formats. Reject encrypted or malformed inputs with a correction path. Quarantine before parsing. Sandbox untrusted parsing with minimal permissions, no ambient secrets and restricted network access. Include malware screening before a business pilot.
- **Data lifecycle.** Private buckets, short grants, transport encryption and verified storage encryption. Never put raw files, full account details, tokens or signed URLs in telemetry. Mask identifiers in the viewer. Document retention by data class and delete expired originals, derived images, embeddings, caches and temporary copies. Test access revocation and backup expiry.
- **Audit.** Record organization, authenticated actor or worker, event time, subject revision, reason, request ID and minimized change summary. Restrict updates/deletes on audit tables, separate operator and approver privileges and verify audit exports. Escape spreadsheet formulas on CSV export.
- **Environment separation.** Distinct credentials, databases and buckets for demo and pilot. Restrict origins, use managed secrets and rotate on suspected disclosure. Require MFA for privileged business roles. Document a kill switch for ingestion and external AI. Never enable legacy anonymous endpoints against tenant data.
- **Failure handling.** If storage or database is unavailable, do not acknowledge an uncommitted upload. If the worker stalls, show the last stage, reclaim safely and alert on oldest queued age. If a control fails, suspend decisions rather than bypassing it. Keep original evidence available during provider outages where possible.

## 11. Verification and measurement

| Area | Proof required |
|---|---|
| Correctness | Parameterized money and matching tests for section 7. Golden documents for digital, scanned, multipage and low-confidence cases. All mandatory holds enforced. |
| Isolation | Two workspaces with identical PO and invoice numbers. Cross-tenant reads, writes, job access, vector results, previews and exports must fail. Exercise real Postgres RLS through a non-owner role. |
| Recovery | Kill worker after claim and after result submission. Simulate duplicate dispatch, delayed callback, quota exhaustion and sleeping API. Assert one committed result and no missing accepted jobs. |
| ML | Track exact duplicate recall separately from final review routing. Reproduce existing synthetic failures before tuning. Report precision, recall, false positives, cohort sizes and skipped rows with time-safe histories. |
| Retrieval and investigation | Build a reviewed question set including unanswerable, conflicting, cross-tenant and superseded-policy cases. Compare keyword, vector and hybrid Recall@5, MRR, citation support, correct abstentions, tool calls and latency. |
| Operations | Measure API p50/p95, peak RSS, queue age, documents/minute, worker startup, OCR, scoring, end-to-end p95, errors and cost per document. Split cold/warm, digital/scanned, file sizes and concurrency. Report test hardware and commit. |
| User value | Walk a reviewer through the same cases manually and with LedgerFlow. Track elapsed time, overrides and disagreements. Have a second reviewer adjudicate differences. |

Start load tests locally at 1, 5 and 10 concurrent uploads. Use a small authorized cloud smoke test under quota. Never present the historical 11 ms scoring interval as upload-to-review latency. Track experimental targets separately from published measurements.

## 12. Implementation plan

Estimate **16 weeks at 12–15 focused hours/week** for the portfolio track. This is a planning assumption. Cut optional AI and integration work first if fundamentals take longer. Start user interviews in week 1 and revisit the workflow after each working slice. The business pilot has a separate readiness gate.

| Phase | Build in this order | Exit demonstration |
|---|---|---|
| 0 · Week 1 · Baseline | Preserve current commit, inventory tests and secrets by name only, resolve runtime versions, reproduce existing workflow, profile imports, create fictional input set, interview 3–5 reviewers about their last disputed bill. | Clean clone runbook, baseline report including failures, agreed fixture outcomes and first workflow diagram. |
| 1 · Weeks 2–3 · Isolation | Local Compose, Postgres, Alembic, auth adapter, memberships, restricted DB role, RLS, private storage and audit. Rehearse legacy import. | Atlas and Birch can use identical IDs without seeing each other's data. Restore a test snapshot. |
| 2 · Weeks 4–5 · Buyer records | Vendors, approved PO revisions, receipts, budgets, CSV mapping and preview, structured policy editor. | Enter PO-101 manually and import equivalent data in the other workspace. Repeated import creates no duplicates. |
| 3 · Weeks 6–7 · Review slice | Factor local pipeline, extract PO references, correct fields, match lines, compare budget, show evidence and enforce human transitions. | Walk every section 7 example from original invoice to audit trail with AI disabled. This is the first usable product. |
| 4 · Weeks 8–9 · Durable asynchronous processing | Follow blocks 4.1–4.8 for local Docker, PostgreSQL jobs, availability, recovery and demo mode. | Stop the worker, queue a synthetic document, close the browser and explore the demo. Restart and verify exactly one committed result. Cloud processing with the laptop off is deferred. |
| 5 · Weeks 10–11 · Policies | Versioned policy ingestion, approved rule sources, keyword baseline, embeddings, hybrid retrieval and citations. | Switch tenants on an equivalent fictional case and explain 2% vs 5% with correct page citations. Show retrieval comparison and missing-evidence behavior. |
| 6 · Week 12 · Investigation | Bounded read-only tools, optional Groq adapter, evidence validation, draft messages, rate limits and templates. | Run once with AI enabled and once with the provider unavailable. Financial outcomes must agree. |
| 7 · Weeks 13–14 · Reliability | Concurrent approval tests, quota enforcement, tracing, reporting, retention jobs, failure drills, accessibility and onboarding review. | Demonstrate duplicate delivery, revoked access, failed job recovery and measured capacity. No stale or duplicate approval. |
| 8 · Weeks 15–16 · Portfolio | Finish demo workspaces, CI, reproducible benchmarks, architecture decisions, setup guide, short walkthrough and limitations. | Another developer starts the project from a clean checkout. A reviewer completes seeded and live paths independently, with unavailable features clearly labeled. |
| 9 · After validation · Pilot | Confirm partner requirements, approve environment and data use, train operators, rehearse rollback and run shadow comparisons. | Finance owner signs off on measured outcomes and remaining risks before considering any operational reliance. |

### First implementation backlog

| Order | Small pull request | Completion check |
|---|---|---|
| LF-001 | Baseline and developer setup | Record existing lint, test and build results on Python 3.11 and a compatible Node version. Identify unrelated failures. No feature changes. |
| LF-002 | Reference fixtures | Two organizations, two rule sets, one PO, receipts, previous bills, synthetic PDF and expected discrepancy codes. Include 2% boundary and budget reservation. |
| LF-003 | Database bootstrap | Clean PostgreSQL migration and rollback rehearsal. Legacy SQLite remains untouched. |
| LF-004 | Tenant authorization | Two-organization isolation tests pass for database and API. No client-selected audit identity. |
| LF-005 | Private upload and storage | Recoverable upload, validation, expiration and denied cross-workspace download. |
| LF-006 | Procurement records | Create and approve a PO, post a receipt and allocate a budget from independent sources. |

## 13. Engineering workflow

Use short-lived `feat/<name>` branches, Conventional Commits and focused PRs. Preserve a reachable InvoiceGuard baseline before migrating. No secrets, customer data, generated uploads or large weights in Git. Keep model provenance in `ml/artifacts/model_manifest.json`. Record decisions and update progress and changelog with each milestone.

- **Every PR** runs Ruff, pytest, database integration tests where relevant, frontend lint, strict type checks, Vitest and production build. Check generated OpenAPI drift. Add Playwright for upload, correction and approval. Validate clean installs on Windows, macOS and Linux.
- **Before deployment** check migrations against a restored snapshot, verify dependency licenses, test worker/API contract compatibility, deploy additive schema first, then compatible API and worker, then UI. Remove deprecated fields only after the rollback window.
- **After deployment** verify health, tenant boundaries, sample upload, job completion and audit output. Pause dispatch on incompatible results. Keep previous image versions and runbooks for restore, quota exhaustion, provider outage and incident escalation.

## 14. Release gates

### Portfolio release

- [ ] Fictional data and isolated demo accounts only. No unrestricted anonymous document uploads.
- [ ] Core workflow and evidence remain usable with external AI off. With the worker stopped, demonstrate the read-only demo and queued uploads on an independently running API. Restart the worker and verify one committed result. Laptop-off live processing remains a deferred cloud gate.
- [ ] Current CI is green, clean clone verified, representative performance and accuracy reports published with limitations.
- [ ] Confirm terms, licenses and charge controls. The repository MIT license alone does not resolve dependencies. [PyMuPDF documents AGPL and commercial options](https://pymupdf.readthedocs.io/en/latest/about.html). Review applicable obligations and choose a compatible distribution or evaluated alternative before public release.

### Business pilot

- [ ] Identify accountable finance owner, data owner and support contact. Confirm actual source of truth, currency and rounding, approval matrix, exception rules, policy dates and record retention.
- [ ] Review commercial hosting eligibility, approved processors, regional storage, data handling agreements and applicable privacy and accounting obligations with qualified reviewers. Replace any unsuitable demo provider. No assumption of regulatory certification.
- [ ] Separate pilot data and access. Complete threat review, dependency scanning, isolation tests, MFA, deletion and restore drills. Agree recovery time and maximum acceptable data loss, then measure both.
- [ ] Confirm workload, funding and capacity including backup and monitoring. Document fallback to the existing manual process. Assign incident response and escalation responsibilities.
- [ ] Run in shadow mode and compare with actual finance decisions on an agreed sample. Investigate every missed mandatory hold. Stop on unauthorized access, unexplained money differences or loss of traceability. Record partner acceptance before expanding scope.

**What to postpone.** Introduce a separate broker only if queue contention is measured. Add a dedicated search service only if Postgres misses retrieval targets. Build the first ERP connector after a partner confirms access, field mappings, sync direction and ownership. Payments and automated external actions require a separate design and approval.
