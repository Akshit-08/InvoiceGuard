# LF-004 | Organization access

The [v2 FastAPI factory](../backend/app/ledgerflow.py) serves only LedgerFlow identity routes. Keep the anonymous InvoiceGuard v1 app on an isolated development database. No frontend sign-in, file access or invoice authorization is included here.

## How a request works

1. Send a Supabase user access token in the Authorization header using the Bearer scheme. The [verifier](../backend/app/modules/identity/access.py) uses the configured HTTPS issuer's public keys, ES256 or RS256, issuer, authenticated audience, expiration and UUID subject. Anonymous and service-role tokens are rejected. Never put a service key in the client.
2. The URL supplies a workspace ID. The verified subject supplies identity. Token metadata cannot grant workspace privileges. Each request runs as a restricted database login in one transaction with transaction-local actor and workspace settings.
3. PostgreSQL checks an active membership for that pair. The same person can be a buyer at Atlas and manager at Birch. Unknown and inaccessible workspaces both return 404. A missing or invalid identity returns 401. Insufficient privileges within a workspace return 403.
4. A manager's financial permissions do not grant membership administration. Admins cannot change their own membership. Auditors can read scoped membership history. Other role names are buyer, receiving, accountant and finance_head. These financial permissions describe future features. No payment or approval route exists here.
5. A membership change and its audit row commit together. A database trigger takes the actor from the verified transaction, never a request field. The client supplies a target UUID, reason and request key. Revocation is effective on the next request even with an unexpired token. Token signature checks alone do not detect a global sign-out before token expiry.

## This Windows checkout

The portable cluster in the [LF-003 guide](LF-003_POSTGRES.md) has already been upgraded to 0002_memberships. The restricted login lf_runtime has been provisioned and its generated password is stored locally under .venv/lf003/runtime-pass.txt. Keep that file private. The server was stopped after startup verification. There are no enrolled organizations yet. After starting PostgreSQL, use a separate PowerShell session for the runtime with an actual issuer configured.

```powershell
$secret = Get-Content -Raw .venv/lf003/runtime-pass.txt
$env:LEDGERFLOW_RUNTIME_URL = "postgresql://lf_runtime:${secret}@127.0.0.1:55439/ledgerflow_dev"
# Set LEDGERFLOW_JWT_ISSUER to your own project issuer before launch.
& .venv/lf001/source/.venv/Scripts/python.exe -m uvicorn backend.app.ledgerflow:create_app --factory --port 8001
```

## Provisioning

Follow [LF-003](LF-003_POSTGRES.md) for PostgreSQL. Install `python -m pip install -r backend/requirements-identity.txt "uvicorn[standard]>=0.28,<1"`. In an administrative shell, configure LEDGERFLOW_MIGRATION_URL and run `python -m alembic upgrade head`. Never expose the migration URL to the API.

Use a dedicated login for this database only. In psql as the database administrator, create it once and set its password interactively:

```sql
CREATE ROLE lf_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
\password lf_runtime
```

From the project root run `python -m scripts.grant_ledgerflow_runtime lf_runtime` as the migration owner. Grant the login no other roles. Keep the ledgerflow schema private and outside public API exposure. The membership helper and audit trigger use their owner's privileges with a fixed search path. They rely on the migration owner owning the tables. The runtime login must never own those tables or bypass RLS. Its credentials are server-only. Anyone with arbitrary SQL access as this login can set transaction context, so clients must only go through the API.

Verify both UUIDs in the target Supabase Auth project. Create a workspace **once** from the operator shell, replacing the placeholders with the existing users' UUIDs. The command prints a new organization ID. Running it again creates another organization. Only an operator with database owner credentials can bootstrap the first admin.

```text
python -m scripts.bootstrap_ledgerflow_org --name "Atlas" --first-admin ADMIN_UUID --operator OPERATOR_UUID
```

In a separate runtime shell export only LEDGERFLOW_RUNTIME_URL (the restricted PostgreSQL login URL) and LEDGERFLOW_JWT_ISSUER (for example `https://PROJECT_REF.supabase.co/auth/v1`). The factory reads process environment variables, without loading the legacy .env file. Use `python -m uvicorn backend.app.ledgerflow:create_app --factory --port 8001`. The existing v1 launcher remains unchanged. Configure an asymmetric signing key with the [Supabase JWT instructions](https://supabase.com/docs/guides/auth/jwts).

## API examples

Prefix `/api/v2/orgs/{org_id}`. All operations require a valid token.

| Request | Access |
|---|---|
| GET workspace prefix | Active member. Returns current identity, organization name, roles and permissions. |
| GET /members | Admin. Up to 100 records, use offset for later pages. |
| PUT /members/{user_id} | Admin changing another member. Use an existing Supabase Auth subject as the target. |
| GET /membership-events | Admin or auditor. Most recent 100 first, use offset for later pages. |

For PUT send `Idempotency-Key` with a fresh UUID per logical change. The body for a new member is:

```json
{"roles":["buyer"],"active":true,"expected_revision":0,"reason":"Procurement assignment"}
```

Use the last returned revision for edits. Set active to false to revoke, keeping at least one known role on the inactive record. Repeat the exact key and body to replay the original response. A different payload with the same key or stale revision returns 409. The API rejects extra fields, including actor_id. Membership changes serialize per workspace. Identity references are UUIDs, not local passwords or a copy of the Auth directory. Verify target UUIDs out of band. Email invitations and directory lookup are deferred.

## Verification

Set LEDGERFLOW_TEST_ADMIN_URL as described in LF-003, using a dedicated local cluster with permission to create disposable databases and roles. Install pytest and httpx. Run:

```text
python -m pytest backend/tests/integration/test_tenant_authorization.py backend/tests/integration/test_ledgerflow_migrations.py backend/tests/unit/test_ledgerflow_database.py -q
```

Tests use a temporary PostgreSQL login, signed ephemeral tokens and a local public key set. No network call to Supabase is needed. Without the local admin URL the integration tests skip. Before a pilot, separately validate the deployed provider's issuer, key rotation and token expiration, restrict the API environment and add rate limits. A populated membership history deliberately blocks downgrade. Do not drop history to work around that protection.
