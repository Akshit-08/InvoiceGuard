# LF-002 | Office-chair purchase

InvoiceGuard flags anomalies for human review. It does not determine fraud.

Everything here is fictional. INR, physical goods, one order line, no tax, freight or discounts. These are reference cases for [LedgerFlow section 7](../../../docs/LEDGERFLOW_BLUEPRINT.md#7-reconciliation-and-budget-rules). No database import is required.

## Try one example

Open [Atlas INV-49](atlas-INV-49.pdf) or [Birch INV-49](birch-INV-49.pdf). Both suppliers claim 10 chairs at ₹5,200. Look up PO-101 and receipt GRN-98 in [records.json](records.json). Start with only that receipt.

| Evidence | Amount |
|---|---:|
| Approved order, 10 at ₹5,000 | ₹50,000 |
| Accepted, 8 at ₹5,000 | ₹40,000 |
| Supplier claim, 10 at ₹5,200 | ₹52,000 |
| Difference from goods accepted at the agreed rate | ₹12,000 |

Two unreceived chairs at the agreed rate explain ₹10,000. The unit price increase across ten billed chairs explains the remaining ₹2,000. Do not add the ₹2,000 again. Both organizations hold the invoice. Atlas also records a price exception.

Now include GRN-99 for the remaining two chairs. The 4% increase exceeds [Atlas's 2% limit](atlas-policy.txt) and stays within [Birch's 5% limit](birch-policy.txt). Atlas routes to a manager. Birch routes to an ordinary human reviewer. Neither result authorizes a payment.

## Seed the buyer records in a disposable database

The [imported chair test](../../../backend/tests/integration/test_tenant_authorization.py) reads records.json and runs the purchasing steps through LedgerFlow. With the [local PostgreSQL test environment](../../../docs/LF-003_POSTGRES.md) and LEDGERFLOW_TEST_ADMIN_URL configured for a disposable loopback server, run this from the repository root.

```powershell
python -m pytest backend/tests/integration/test_tenant_authorization.py::test_imported_chair_workspaces -q
```

The same buyer imports identical vendor and PO CSVs in Atlas and Birch. A separate manager approves each order. Finance posts FIN-01 for ₹1,00,000 for January 2027 in each workspace. Receiving records GRN-98 in both and GRN-99 only in Birch. Replaying both files must leave Atlas at eight chairs and Birch at ten. The test drops its temporary database afterward. It never seeds your hosted workspaces.

This covers the buyer records only. The budget is the starting allocation. The spent and reserved amounts, earlier invoice allocations and matching outcomes in the reference cases remain inputs for later reconciliation work.

## Fixture contract

1. Choose one organization and one case from [scenarios.json](scenarios.json). Materialize an independent copy of the source records for that organization. Reused external IDs are intentional. Never join across workspaces. Use only the selected organization's policy and buyer name.
2. Include only the listed receipts and posted prior bills. The catalog includes alternatives, not a cumulative history. The budget's spent amount already includes any selected posted bills. Never subtract them again from free funds.
3. Select the budget snapshot and apply any bill overrides to a fresh copy of INV-49. The PDFs represent the original bill only. Alternate quantities and prices are structured test inputs. Missing order means the invoice still cites PO-101 but the buyer record cannot be found. Unverified OCR is a simulated review state, not an actual OCR benchmark.
4. Compare against [expected.csv](expected.csv) by case and org. Keep this answer key out of production inputs. Blank numeric cells mean checks were deferred for missing evidence. Blank codes mean no discrepancy. Codes separated by a vertical bar are simultaneous findings. HOLD takes priority over escalation.
5. [transitions.json](transitions.json) specifies future concurrency and stale-decision tests. INV-50 copies INV-49 with a distinct ID, competing for the same quantity. Either contender may win. Policy v2 is a simulated superseding rule effective on the invoice date. These records specify outcomes, not executed transactions.

### Cases worth checking

| Case | What it catches |
|---|---|
| partial / full | Same invoice, different evidence and policies |
| atlas_boundary / birch_boundary | Exactly 2% or 5% is allowed by that policy |
| above_both | ₹5,250.01 exceeds both thresholds. Compare unrounded amounts. |
| previously_billed | Four plus two already billed, leaving four available. A request for six exceeds availability by two. |
| reserved | ₹50,000 earmarked for this PO plus ₹3,000 free. The ₹52,000 bill needs only ₹2,000 from free funds. |
| limited | ₹50,000 requested against ₹46,000 free leaves a ₹4,000 shortfall. |
| missing_order / uncertain_ocr | Stop and seek evidence before computing a decision |

## Verification

From the repository root with backend dependencies installed, run `python -m pytest backend/tests/golden/test_ledgerflow_fixtures.py -q`. Regenerate only the two fictional PDFs with `python scripts/render_ledgerflow_samples.py`. Tests compare visible PDF text, extracted fields, evidence positions, policy references and the arithmetic of the handwritten expectations. The renderer uses invariant metadata.

The v1 PDF reader sees PO-101 as a token. The heuristic extractor currently leaves the structured PO number empty. Test structured linkage when implementing the review slice. These checks do not establish tenant isolation, database locking or live approval behavior. Follow the [isolated runbook](../../../docs/LF-001_BASELINE.md) for the full legacy suite.
