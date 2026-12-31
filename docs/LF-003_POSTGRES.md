# LF-003 | PostgreSQL and Alembic

[LedgerFlow plan](LEDGERFLOW_BLUEPRINT.md#12-implementation-plan) · [First revision](../backend/migrations/versions/0001_organizations.py) · [Rehearsal](../backend/tests/integration/test_ledgerflow_migrations.py)

InvoiceGuard v1 keeps its existing SQLite configuration and startup behavior. LedgerFlow v2 has separate SQLAlchemy metadata and a dedicated PostgreSQL URL. Running the existing API will **not** create a LedgerFlow database, import invoices or apply migrations.

## What changes on upgrade

- Alembic creates the private `ledgerflow` namespace and its `alembic_version` bookkeeping table. Use a dedicated database and schema owned by the migration user. Even online inspection commands can initialize the namespace.
- Revision `0001_organizations` creates `ledgerflow.organizations` with a server-generated UUID primary key, a required nonblank display name up to 200 characters and a timezone-aware creation timestamp. Names are labels, UUIDs distinguish organizations.
- PostgreSQL row-level security is enabled with no user policies. Public table access is revoked. Only use the owner connection for administration. The owner can bypass RLS. Restricted application credentials, membership and authorization policies come in LF-004.
- Rolling back this revision locks the table and refuses to drop a populated table. A successful rollback leaves the namespace and empty version table available for the next upgrade. No schema-wide drop is used.

## Local developer setup

Run from the repository root in a Python 3.11 virtual environment. For migrations alone, `python -m pip install -r backend/requirements-db.txt "pytest>=8,<9"` is sufficient. The full backend requirements include these database dependencies. Use a regular direct PostgreSQL connection for DDL. Do not use a transaction pooler, browser credentials or the v1 DATABASE_URL. No personal Supabase account is needed.

### Option A · Docker Compose

Install Docker with Compose. Use a fresh local password made of URL-safe characters. Store it privately for restarts. The named volume persists its original password after the first initialization. Do not commit it. These examples use a generated hex password in the current shell.

PowerShell:

```powershell
$env:LEDGERFLOW_POSTGRES_PASSWORD = python -c "import secrets; print(secrets.token_hex(24))"
$env:LEDGERFLOW_POSTGRES_PORT = "55432"
docker compose up -d --wait db
$server = "postgresql://lf_admin:${env:LEDGERFLOW_POSTGRES_PASSWORD}@127.0.0.1:${env:LEDGERFLOW_POSTGRES_PORT}"
$env:LEDGERFLOW_MIGRATION_URL = "$server/ledgerflow_dev"
$env:LEDGERFLOW_TEST_ADMIN_URL = "$server/postgres"
```

Bash:

```bash
export LEDGERFLOW_POSTGRES_PASSWORD="$(python -c 'import secrets; print(secrets.token_hex(24))')"
export LEDGERFLOW_POSTGRES_PORT=55432
docker compose up -d --wait db
server="postgresql://lf_admin:${LEDGERFLOW_POSTGRES_PASSWORD}@127.0.0.1:${LEDGERFLOW_POSTGRES_PORT}"
export LEDGERFLOW_MIGRATION_URL="$server/ledgerflow_dev"
export LEDGERFLOW_TEST_ADMIN_URL="$server/postgres"
```

The [Compose service](../compose.yaml) binds only to loopback. It uses the pgvector image for PostgreSQL 17. Enabling the vector extension is deferred until a migration needs it. Stop with `docker compose stop db`. The volume is preserved. Restore your saved password in subsequent shells instead of generating a new one.

### Option B · Existing local PostgreSQL

Create an empty `ledgerflow_dev` database owned by a dedicated migration user. Export LEDGERFLOW_MIGRATION_URL in the shell as `postgresql://user:password@127.0.0.1:port/ledgerflow_dev` with URL-encoded credentials. Alembic deliberately does not load .env. The test admin URL is optional and must point to the local maintenance database named postgres with permission to create disposable databases.

### This Windows workspace only

A portable PostgreSQL 17.12 cluster is already initialized under the ignored `.venv/lf003` directory. This is a local convenience, not required by CI. Its development database is at head. For this checkout only, run from the repository root in PowerShell. The server runs in this terminal until stopped. Use a separate terminal for the second block.

```powershell
$pg = "$PWD\.venv\lf003"
$bin = "$pg\node_modules\@embedded-postgres\windows-x64\native\bin"
& "$bin\postgres.exe" -D "$pg\pgdata" -p 55439 -h 127.0.0.1 -B 1024
```

```powershell
$pg = "$PWD\.venv\lf003"
$bin = "$pg\node_modules\@embedded-postgres\windows-x64\native\bin"
$py = "$PWD\.venv\lf001\source\.venv\Scripts\python.exe"
$server = "postgresql://lf_admin:$(Get-Content -Raw $pg\pgpass.txt)@127.0.0.1:55439"
$env:LEDGERFLOW_MIGRATION_URL = "$server/ledgerflow_dev"
$env:LEDGERFLOW_TEST_ADMIN_URL = "$server/postgres"
& $py -m alembic current
& $py -m alembic check
& $py -m pytest backend/tests/unit/test_ledgerflow_database.py backend/tests/integration/test_ledgerflow_migrations.py -q
& "$bin\pg_ctl.exe" -D "$pg\pgdata" -w stop
```

Keep `pgpass.txt` private. This temporary local cluster is for synthetic development only. Removing or recreating .venv also removes the cluster. Use persistent, backed-up storage for any non-disposable records.

## Rehearsal and daily commands

With the virtual environment active and the appropriate shell variables set:

```bash
python -m alembic upgrade head --sql
python -m alembic upgrade head
python -m alembic current
python -m alembic check
python -m pytest backend/tests/unit/test_ledgerflow_database.py backend/tests/integration/test_ledgerflow_migrations.py -q
```

The first command previews SQL with no database access. The next applies all pending revisions. Current shows the installed revision. Check compares managed model metadata with the database, but does not validate every constraint, permission or RLS policy.

The integration test creates a unique `lf_test_<uuid>` database on a local server and drops only that database in teardown. It upgrades twice, checks for drift, runs `downgrade base`, verifies unrelated data survived, then reapplies head. It checks UUIDs, timestamps, blank-name rejection, RLS status and refusal to drop populated organizations. Without LEDGERFLOW_TEST_ADMIN_URL the real database test skips. The CI job supplies it explicitly. Never rehearse a downgrade on a shared database.

For a future change, import the model in `backend/migrations/env.py`, run `python -m alembic revision --autogenerate -m "describe change"` against local head and review both directions, including grants, data transformations and rollback safety. Keep applied revisions immutable. Run the isolated tests again before merging. For the full legacy suite follow [LF-001 isolation instructions](LF-001_BASELINE.md).

## Local verification · 31 December 2026

Python 3.11.18, Alembic 1.20.1, psycopg 3.3.11 and native PostgreSQL 17.12. Seven migration checks passed. Full isolated backend suite with prepared model cache passed 126/126. Ruff passed. Original SQLite checksum unchanged. Docker Compose and GitHub-hosted CI were not executed on this machine.
