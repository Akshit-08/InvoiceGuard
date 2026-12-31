# LF-006 | Procurement records

InvoiceGuard flags anomalies for human review. It does not determine fraud.

## Upgrade the existing development project

Use synthetic records only. Stop the local API. Keep the existing workspace, Supabase project and private bucket. From the repository root, run each line separately in PowerShell. Stop on any error.

```powershell
$py = ".\.venv\lf001\source\.venv\Scripts\python.exe"
& $py -m scripts.ledgerflow_supabase upgrade
& $py -m scripts.ledgerflow_supabase serve-storage
```

Confirm the development project reference and enter the database owner password privately. Expect `CSV import schema ready (0007_import_batches).` This includes procurement and [audit access](FOUNDATION_CHECKS.md). Do not repeat setup or enrollment. For serve-storage enter the backend secret and restricted runtime password as in [LF-005](LF-005_STORAGE.md). Keep credentials out of chat, Git and the browser. For a procurement-only session, serve works without a storage key.

In another terminal run `npm run dev:ledgerflow --workspace frontend`. Open http://localhost:5174/login. Keep the existing unrelated account outside Atlas for isolation checks.

## Demo with two additional confirmed accounts

1. Sign up two new test accounts you control. Confirm their email addresses. In Supabase Authentication → Users verify each email and copy its user UUID.
2. Sign in as the existing Atlas admin. Under Procurement → Add a workspace member, enter the first UUID, select buyer and receiving and give a reason such as “Synthetic purchasing exercise”. Grant the second account manager and finance head in the same way. This form creates new memberships only. Avoid assigning the same person both tasks in a real organization when duties must be separated. The API always refuses approval by the submitting user, even with multiple roles.
3. Sign out between users or use separate browser profiles. Refresh the workspace after another user posts a record. If you just granted access, refresh the workspace list.
4. As buyer, add vendor V-07, Office Supplies. Submit PO-101 at current revision 0 with department Operations, category Furniture, SKU CHAIR-1, description Office chair, unit each, quantity 10 and unit price 5000.00. The price is in INR. Expect submitted revision 1. The buyer can add additional lines or submit a replacement before approval by entering the current revision and the full revised order.
5. As manager, review the vendor, scope, quantity and unit rate, then approve PO-101 revision 1. The approved order is locked. As finance head, post FIN-01 for Operations / Furniture in January 2027 for 100000.00. This independent allocation is the starting amount in LF-002. It does not yet account for prior spending.
6. As receiving staff, select PO-101 line 1. Post GRN-98 for 8 accepted on 2027-01-05 and GRN-99 for 2 accepted on 2027-01-08. Expect net received 8, then 10. A repeated GRN on the same line must fail. To exercise returns on a separate demo order, post a positive quantity with movement Returned and a fresh reference. A return reduces the net amount. Do not enter negative numbers.
7. Reopen Atlas and confirm the approved order, movements and allocation persist. Check that the unrelated account still cannot open Atlas. A failed or interrupted submission can be checked with Refresh. Avoid changing references until the previous outcome is known.

## Data and API

All endpoints use /api/v2/orgs/{org_id}. Send a verified bearer token and a UUID Idempotency-Key on each write. Same actor, key and payload replay the original response. Conflicting reuse returns 409. Permissions are rechecked before replay.

| Action | Route | Who can write |
| --- | --- | --- |
| Register vendor | POST /vendors | Buyer |
| Submit full revision | POST /purchase-orders | Buyer |
| Approve latest revision | POST /purchase-orders/{order_id}/approve | Different manager |
| Accept or return goods | POST /receipts | Receiving |
| Allocate INR funds | POST /budgets/entries | Finance head |
| Read snapshot | GET /procurement | All active workspace roles |

The runtime has SELECT and INSERT privileges on procurement tables. PostgreSQL checks organization, actor and role. The API serializes writes with the same workspace transaction lock used for membership updates and commits each event with its business rows. Every approved order references a specific submitted revision. Receipt lines reference both that approval and the exact order line. A receipt number can span lines of the same order, date and movement kind. This version requires chronological posting per line. Missing receipt history remains distinct from a recorded net of zero.

Use decimal strings for amounts (2 places), unit rates (4) and quantities (6). Currency is INR. Department and category labels should match exactly. Budget entries are positive allocations with unique finance references. No upload can create these records. The snapshot is intended for small fictional workspaces. Before business use add paginated reads, narrower read scopes, business-date and period controls, amendment and reversal workflows, and explicit accounting rules. CSV preview and import, reservations, spending and invoice reconciliation belong to later work. No payment or automatic financial approval is performed.
