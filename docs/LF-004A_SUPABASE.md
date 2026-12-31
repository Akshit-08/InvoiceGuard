# LF-004A | Hosted development rehearsal

Run from the repository root with Python 3.11+, backend/requirements-identity.txt, httpx, certifi and uvicorn installed. The v1 app, local PostgreSQL cluster and frontend remain separate. This uses Supabase Auth and hosted PostgreSQL with local FastAPI. Only use an empty, dedicated development project with synthetic data.

Create an ignored .venv/lf004a.json with the public values below. The host field is optional. Find it in [Connect](https://supabase.com/docs/guides/database/connecting-to-postgres) under Session pooler, port 5432. Enter the hostname alone. Keep ledgerflow outside the exposed schemas.

    {"ref":"YOUR_PROJECT_REF","publishable_key":"sb_publishable_...","host":"YOUR_SESSION_POOLER_HOST"}

Download the database CA from Database Settings → SSL Configuration in the [Supabase dashboard](https://supabase.com/docs/guides/platform/ssl-enforcement). Save it as .venv/supabase-ca.crt. The helper uses this certificate for PostgreSQL with verify-full and otherwise falls back to the public CA bundle. Keep hostname verification enabled.

Use an interactive terminal. Never paste passwords into chat, commands or config. Keep both database passwords separately in a password manager. Use a fresh shell without admin environment variables. Run each command separately and stop on errors.

1. Run `python -m scripts.ledgerflow_supabase check` for Auth settings and the signing keys. No database changes.
2. Run `python -m scripts.ledgerflow_supabase setup` once. Confirm the project reference, supply the existing database password and choose a new random runtime password of 20+ characters. Alembic creates the private schema through 0006 on fresh installs. Existing 0002 projects should use [the upgrade command](LF-004B_AUTH.md). Role creation and grants commit separately. If the final runtime check fails after commit, investigate the connection with serve before retrying anything. Never drop an existing role to retry.
3. In Authentication → Users create two distinct confirmed email/password test accounts you control. Use the first as operator and admin. Run `python -m scripts.ledgerflow_supabase enroll` with the database owner password and first user UUID. Save the printed workspace UUID. Enrollment refuses an existing workspace.
4. Run `python -m scripts.ledgerflow_supabase smoke` with the restricted password, workspace UUID, then both test logins in order. This uses FastAPI in process and real Supabase sessions. Expect 401 without login, 200 for the admin and 404 for the outsider on the same pooled connection. Each test login is signed out locally.
5. Run `python -m scripts.ledgerflow_supabase serve` with the restricted password to start the API at http://127.0.0.1:8001/docs. Stop with Ctrl+C.

The helper is for development. Hosted API deployment and frontend login are separate. Never point disposable database tests at Supabase.
