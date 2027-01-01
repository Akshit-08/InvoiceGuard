# Phase 3 | Invoice review and simulation

InvoiceGuard flags anomalies for human review. It does not determine fraud.

LedgerFlow compares a supplier's claim with the approved order, net receipts, committed quantities, monthly budget and published rules. An approval here only posts to the workspace simulation. It does not pay a supplier or write to an external ledger. Use fictional documents only.

## Upgrade the existing development project

Stop the API. From the repository root, run the following PowerShell commands one at a time. Stop on any error. Keep the existing Supabase project, accounts, private bucket and restricted login. The full development environment already includes PyMuPDF and RapidFuzz. If you previously installed only the identity requirements, refresh them with `& $py -m pip install -r backend/requirements-identity.txt` after assigning $py. For local OCR use the full backend requirements.

```powershell
$py = ".\.venv\lf001\source\.venv\Scripts\python.exe"
& $py -m scripts.ledgerflow_supabase upgrade
& $py -m scripts.ledgerflow_supabase serve-storage
```

Confirm the development project and privately supply the owner password for the upgrade. Expect `Invoice review schema ready (0009_reviews).` Use the existing backend secret and restricted runtime password for serve-storage. In a second terminal run `npm run dev:ledgerflow --workspace frontend`. Open [LedgerFlow](http://localhost:5174/login) and refresh or sign in again.

## Prepare Atlas

Reuse [LF-006 buyer records](LF-006_PROCUREMENT.md) and the [LF-008 Atlas policy](LF-008_POLICIES.md). Check the following before adding anything. The examples assume a workspace without other commitments in this budget or on this order.

| Record | Expected |
|---|---|
| Vendor | V-07, Office Supplies |
| Approved PO | PO-101, Operations / Furniture, CHAIR-1, 10 each at ₹5,000 |
| Receipts | GRN-98 for 8 and GRN-99 for 2, net 10 |
| Budget allocation | FIN-01, January 2027, Operations / Furniture, ₹1,00,000 |
| Price policy | Published above 2%, manager, effective on 15 January 2027 |

The LF-007 order PO-CSV-101 is a different order. Its desk line is unrelated to INV-49. Do not change an existing receipt to force a test outcome.

## Five hosted checks

1. **Set up the budget once.** As Finance head open Invoice review → Open inbox → Simulation · prior spend and PO reservations. Check the existing entries. If there is no prior spending for this example, select PO-101, Prior spending, reference SPEND-ATLAS-01, January 2027, amount 40000 and reason “Prior January activity outside LedgerFlow”. Post once. This leaves ₹60,000 available. If you skip this step, the base allocation stays ₹1,00,000. The form also supports order reservations, release of unused reservations and budget increases or decreases. Do not count invoices already posted here as prior spending.
2. **Check the source.** As Accountant upload [atlas-INV-49.pdf](../data/samples/ledgerflow/atlas-INV-49.pdf) under Private documents, or reopen its existing verified upload. Open the inbox and select the file. Focus the PO number, SKU or price. Confirm that the highlight lands on the original page. Check buyer Atlas Technologies, supplier Office Supplies, INV-49, 2027-01-15, PO-101, currency INR, CHAIR-1, 10 at 5200, line and grand total 52000. Enter V-07 and unit each after checking buyer records. The optional PO line can be blank. Choose Excluded by source for GST. Enter 0 for discount, charges and rounding only because this example excludes them.
3. **Check the verification gate.** Leave the verification box unchecked, enter a reason and save. Expect EXTRACTION_UNVERIFIED with no approval option. Check the fields again, tick the box, provide a new reason and save. Expect MANAGER_REVIEW, a 4% increase, ₹2,000 price gap and zero shortfall. If only eight were accepted, expect a hold for two chairs with a ₹12,000 gap. Ask receiving to confirm any outstanding evidence, then use Recheck buyer records. Never record an unverified delivery.
4. **Test independent review.** In Next step choose Submit for independent review, enter the reason and confirm. A separate Manager opens the inbox, checks the original and selects Return for clarification with a reason. The accountant should see returned after refreshing. Recheck, then submit again. A separate Manager selects Approve in simulation and confirms the reason. The same person may not upload, edit or submit and also approve. The LF-006 Manager + Finance head account can approve an accountant's submission.
5. **Check history.** Reopen the invoice. Expand Evidence and decisions and view the old unconfirmed revision. Return to the current revision. Download history JSON and inspect the revision trail, source fields, policy version, budget and reasons. Admin or Auditor can download the workspace audit CSV. A copy of a pending or approved invoice should be blocked. Keep the approved example if you want to inspect it later. Reversal requires an independent finance head who did not approve it. It appends a new record.

## Reading the result

The route describes the check at that point. The invoice status describes what people subsequently did. Matched means the invoice can be submitted. It does not mean it has been approved. Both ordinary and manager-review routes require a person. A Finance head route requires the finance role.

- **Awaiting data** means something is unresolved. Examples include a missing order, missing policy, unknown tax basis or ambiguous line. A blank price or quantity is never inferred as zero. For ambiguous items select the correct PO line and record a reason. A supplied SKU and line reference must agree with the selected line. Never clear a conflicting supplier identifier just to submit.
- **Held** means the evidence shows a discrepancy that prevents submission. A policy escalation cannot override a mandatory hold.
- **Pending approval** reserves eligible quantities and funds for 24 hours. Expiration is derived from the timestamp recorded at submission and checked at use time. There is no timer service. Cancel, reject or return releases pending amounts. An expired request requires a new reconciliation. A stale approval returns HTTP 409 and saves a new run. Refresh to see it.
- **Approved** replaces the pending reservation with simulated posted expenditure and quantity. Reversal removes this commitment from future availability without modifying the original record. No live money moves.

## Implementation and limits

Migration 0009_reviews adds invoice_reviews and shadow_entries. The verified document UUID is the invoice ID. Each append stores a revision, actor, request fingerprint, reason and evidence snapshot. The latest event for each invoice determines active commitments. A shared PostgreSQL workspace lock serializes buyer changes, policy publication and review writes. This conservative approach suits the small demo quota. It has not been load tested.

Within /api/v2/orgs/{org_id}, GET /invoices lists the inbox. GET /invoices/{id} returns the current snapshot or a local proposal. GET /invoices/{id}/page?page=0 renders a private page. PATCH /invoices/{id}/extraction saves confirmed or unconfirmed fields. POST /invoices/{id}/reconcile checks again or submits. POST /approvals/{id}/decisions records an action. GET /invoices/{id}/runs and /audit return the timeline. GET and POST /shadow-entries handle simulation adjustments. Use a fresh UUID Idempotency-Key per change and expected_revision for invoice writes.

Local extraction runs on demand. It supports text PDFs and offers OCR for scans with RapidOCR installed. Page links and confidence values are proposals. Table layouts vary and the parser may miss or misread fields. Confirm supplier, buyer, invoice date, unit, SKU and totals manually. The mapping uses one approved INR goods PO per invoice, normalized product descriptions and RapidFuzz when identifiers are absent. The comparison assumes like-for-like unit prices. Unknown tax evidence and mismatched components block progress. Nonzero discounts, charges or rounding require further review because the current PO has no corresponding terms. The app does not validate tax law, identify the legal owner of a vendor, or automate an exception waiver. Shadow amounts come only from records in this workspace. Cloud job recovery, automatic policy retrieval and AI investigation are later phases.

The [reference scenarios](../data/samples/ledgerflow/README.md) and [answer key](../data/samples/ledgerflow/expected.csv) describe independent cases. Do not stack the cases in a shared hosted ledger. For example, with ₹1,00,000 allocated and ₹47,000 previously spent, reserving ₹50,000 for PO-101 leaves ₹3,000 free. INV-49 needs only ₹2,000 more. With ₹54,000 spent and no reservation, a ₹50,000 invoice is ₹4,000 over budget. The automated tests exercise these cases on disposable data.
