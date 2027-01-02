# LedgerFlow Phase 4.7 | Read-only demo

InvoiceGuard flags anomalies for human review. It does not determine fraud.

Open [the local demo](http://localhost:5174/demo/) directly or choose **Explore demo** in the LedgerFlow header. If the frontend is stopped, run `npm run dev:ledgerflow --workspace frontend` from the repository root after installing the workspace dependencies. No credentials, API server, worker, migration or seed step is required.

## Walkthrough

| Check | Scenario | Expected outcome |
|---|---|---|
| A | Clean match | Ten chairs at INR 5,000 each match the approved order and receipt. Human review is still required. |
| B | Quantity gap | Birch received eight chairs. The hold reflects two missing chairs. Its 5% tolerance allows the 4% increase. |
| C | Price increase | Atlas received ten chairs. A 4% price increase exceeds its 2% limit and requires manager review. |
| D | Budget shortfall | Available funds of INR 46,000 leave a shortfall of INR 4,000. The invoice stays on hold. |

Reset demo and reload both return to Clean match. No approval, upload, reservation or job is created. The workspace sign-in link leaves the demo.

## Data and hosting

Each example is a separate fictional variation of [LF-002](../data/samples/ledgerflow/README.md). The clean case uses the approved rate and full receipt with the standard budget. The other cases follow partial/Birch, full/Atlas and limited/Atlas. The invoice cards illustrate each variation. They are not newly extracted PDFs.

The separate HTML entry loads the precomputed examples, React, icons, styles and local fonts. It never initializes the workspace app. Selection stays in component memory. The scenarios remain interactive after loading even if connectivity drops. A fresh visit still needs a server to deliver the files.

Build with `npm run build:ledgerflow --workspace frontend`. Serve `frontend/dist/ledgerflow` at the site root. Resolve `/demo/` to `/demo/index.html` and serve assets before falling back to the application entry for workspace routes. Independent hosting is needed to share the demo while the laptop is off. This block does not deploy a public site.
