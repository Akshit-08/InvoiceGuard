# LF-008 | Structured policy editor

InvoiceGuard flags anomalies for human review. It does not determine fraud.

The editor records a rule that a person has checked against a source. For the Atlas chair example, Finance requires manager review when the unit price rises by **more than 2%**. At exactly 2%, this particular rule would not trigger. The editor can tell you which version applies on a date. Comparing the invoice with the PO and routing the invoice are Phase 3 work.

## Upgrade the existing development project

Stop the local API with Ctrl+C. Use the existing project, runtime login and private bucket. From the repository root in PowerShell, run one command at a time and stop on errors.

```powershell
$py = ".\.venv\lf001\source\.venv\Scripts\python.exe"
& $py -m scripts.ledgerflow_supabase upgrade
& $py -m scripts.ledgerflow_supabase serve-storage
```

Confirm the development project reference and enter your owner password privately. Expect `Invoice review schema ready (0009_reviews).` Use your normal storage secret and restricted runtime password for serve-storage. You can also use `serve` for this exercise without storage. Keep all credentials out of chat and Git. No new bucket or Docker setup is required.

In another terminal run `npm run dev:ledgerflow --workspace frontend`. Open [LedgerFlow](http://localhost:5174/login) and refresh any existing sessions.

## Accounts

Use separate browser profiles or sign out between steps. The existing LF-006 manager with Finance head access can publish. The author must be a different account with Accountant or Finance head access. If you need an author, sign up and confirm a new synthetic test account. Copy its UUID from Supabase Authentication → Users. As Atlas admin, open Procurement → Add a workspace member. Select only Accountant and enter a reason. The form adds new members only. Preserve the unrelated user used to check isolation.

| Role | Policy access |
|---|---|
| Accountant | Read, find, draft and withdraw own unpublished rules |
| Finance head | Accountant policy actions plus review and publish another author's rules |
| Auditor | Read history and find applicable rules |
| Admin alone | Manage membership and download audit history. No publication rights. |
| Buyer, receiving or manager alone | No editor access |

## Hosted checks

1. **Draft.** As the author, open Atlas → Open policies → New draft. Use the values below. Save the draft. Verify the status and that you cannot review or publish it yourself.
2. **Before publication.** Open Find the applicable rule. Choose Unit price increase and 2027-01-15. Leave both scope fields empty. In a fresh workspace expect a missing-rule message. A saved or reviewed draft has no effect.
3. **Independent publication.** Sign in as the other finance head. Check the rule beside the source, tick the confirmation, enter a reason and choose Mark reviewed. Confirm the status is reviewed. Check the clause again, enter a publication reason and choose Publish rule. Confirm the history shows all three actions.
4. **Date lookup.** Use Find the applicable rule for 2027-01-15. Expect version 1, above 2%, Manager. A date before 2027-01-01 should have no applicable rule if this is the first one. This lookup makes no changes.
5. **Conflict protection.** Try New draft with the same measure, scope, priority and overlapping dates. Expect a conflict and cancel. Optionally download the audit CSV as admin or auditor and verify policy.draft, policy.review and policy.publish. Keep reasons free of private source material.

| Field | Atlas example |
|---|---|
| Rule title | Unit price escalation |
| Measure | Unit price increase (%) |
| Department and category | Leave both blank for all of Atlas |
| Operator | Above (>) |
| Threshold | 2.00 |
| Route for human review | Manager |
| Priority | 10 |
| Effective from | 2027-01-01 |
| Through | Leave blank |
| Source document | atlas-policy.txt |
| Section | 4.2 |
| Page | Leave blank for plain text |
| Source excerpt | Unit price increases above 2% require manager review. |
| Reason | Record Atlas procurement policy v1 |

See the [original fictional clause](../data/samples/ledgerflow/atlas-policy.txt). Do not create a 5% Birch rule in Atlas. Birch has a [separate document](../data/samples/ledgerflow/birch-policy.txt).

## Corrections and versions

Withdraw your own unpublished draft with a reason, then select Copy into new draft to correct it. This preserves what the reviewer originally saw. For a published rule use Create next version. Keep the measure, scope and priority, enter a later start date, update the clause and reason, and obtain independent review and publication. A future replacement can mark the predecessor superseded immediately. Date lookup still returns the predecessor through the day before the replacement, subject to its original end date. Publication never extends an expired rule. Use a separate fictional workspace for experiments with new publications. Published history cannot be deleted via the app.

The confirmed invoice date is a calendar date in the organization's local time. End dates are inclusive. A rule limited to both department and category outranks department alone, then category alone, then the whole organization. Within a scope, higher priority wins. Missing or equally ranked conflicting rules require clarification. Labels ignore case and repeated whitespace. Thresholds accept up to two decimal places without a currency or percent symbol.

## Implementation boundaries

Each version contains one typed escalation rule for unit price increase or invoice amount in INR. Both support above and at least, with manager or finance head routing. These settings cannot waive mandatory holds or approve a payment. Source evidence is a manually entered reference and excerpt. The SHA-256 fingerprint covers the stored trimmed excerpt only. It does not verify the source document. Document ingestion, automatic citation retrieval and source conflict analysis belong to Phase 5.

Under /api/v2/orgs/{org_id}, GET /policies lists history. POST /policies creates a draft. POST /policies/{id}/review, /publish and /withdraw require a reason and an Idempotency-Key UUID, as does creation. POST /policies/resolve is a read-only lookup. Workspace authorization and PostgreSQL policies restrict access. Migration 0008_policies adds two append-only tables and refuses to discard populated policy history during downgrade.
