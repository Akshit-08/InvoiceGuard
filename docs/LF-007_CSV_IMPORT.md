# LF-007 | CSV import and data mapping

InvoiceGuard flags anomalies for human review. It does not determine fraud.

## Upgrade the development workspace

Stop the local API. Use the existing Supabase development project, accounts and private bucket. From the repository root in PowerShell, run one command at a time. Stop on errors.

```powershell
$py = ".\.venv\lf001\source\.venv\Scripts\python.exe"
& $py -m scripts.ledgerflow_supabase upgrade
& $py -m scripts.ledgerflow_supabase serve-storage
```

Confirm the development project reference and enter the owner password locally. The upgrade should print `CSV import schema ready (0007_import_batches).` For serve-storage, enter the existing backend secret and runtime password privately. For procurement alone you can use `serve` instead of `serve-storage`. No new accounts or keys are required if you completed [LF-006](LF-006_PROCUREMENT.md).

In a second terminal run `npm run dev:ledgerflow --workspace frontend`. Open [LedgerFlow](http://localhost:5174/login) and sign in with the buyer account. Use synthetic records only. Selecting a file sends its entire contents, including unused columns, to the API for header detection. Remove unrelated data before choosing the file.

## Smoke test

1. Open Procurement → Import CSV → Vendors. Select [vendors.csv](../data/samples/ledgerflow/vendors.csv). Map **code** to **Supplier ID** and **name** to **Supplier Name**. Preview and confirm one vendor.
2. Choose Purchase orders and select [orders.csv](../data/samples/ledgerflow/orders.csv). Matching headers should fill in automatically. Check the two lines for PO-CSV-101. Confirm one order and verify that it is submitted at revision 1. These identifiers avoid the existing LF-006 demo.
3. Choose Preview rows again with the same buyer and file. Expect “Already imported” and only one order. A second buyer or a modified file with the same order number should see a conflict.
4. Try a separate copy with a new order number on both lines and a zero quantity in the last row. Expect a row 3 error and no confirm button. Reopening the original file is safe.
5. Sign in as a different manager and review both lines before approving. Check that the manager without buyer access cannot import. An auditor can check the two CSVImport events in the audit export.
6. For the blueprint parity exercise use a second authorized test workspace with a buyer and manager. In copies of the sample files use vendor V-07, Office Supplies and PO-101, retaining only the chair line. Compare it with the manual [LF-006 order](LF-006_PROCUREMENT.md) and repeat the import there. Leave any isolation-test account outside both workspaces.

## File rules and safeguards

Use UTF-8 comma-separated files with a single header row, up to 512 KiB, 50 unique columns and 500 data rows. Quote cells containing commas. Map a separate column to each field. The header counts as row 1. Quoted multiline records count as one row.

- Vendors require code and name. Import each code once.
- Orders require number, vendor_code, department, category, currency (INR), sku, description, unit, quantity and unit_price. Use a positive quantity with up to six decimal places and a non-negative price with up to four. Omit currency symbols and grouping separators.
- Repeat the same number, vendor and scope for each line of a purchase order. Each order allows up to 100 lines. Duplicate lines block the batch. Use the manual form to revise existing orders. Receipts, returns, budgets and approvals stay separate.
- Preview validates the entire batch. A valid preview stores buyer, workspace, timestamps, type and hashes in import_batches. No raw CSV is stored. Commit verifies the same buyer, source and mapping, rechecks current permissions and conflicts, then writes all records and one audit event together. A retry returns the earlier result. After a timeout, preview the same file with the same mapping.
- Preview metadata persists even for abandoned valid previews. Downgrade refuses to discard this history. No scheduled purge was added.
