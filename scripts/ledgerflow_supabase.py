"""Opt-in LF-004A development setup. Run from the repository root."""

import argparse
import json
import os
import re
import time
from getpass import getpass
from pathlib import Path
from uuid import UUID

import certifi
import httpx
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql

from backend.app.ledgerflow import create_app, runtime_engine
from backend.app.modules.documents.cleanup import cleanup
from backend.app.modules.documents.storage import Supabase
from backend.app.modules.identity.access import TokenVerifier
from backend.app.schemas.worker import WorkerConfig
from scripts.bootstrap_ledgerflow_org import bootstrap
from scripts.grant_ledgerflow_runtime import grant_runtime
from scripts.ledgerflow_worker import pair_workspace

CONFIG = Path(".venv/lf004a.json")
ROLE = "lf_runtime"


def database_url(ref: str, host: str, role: str, password: str) -> sa.URL:
    if not re.fullmatch(r"[a-z0-9]{20}", ref) or not re.fullmatch(
        r"[a-z0-9-]+\.pooler\.supabase\.com", host
    ):
        raise ValueError("Check project reference and session pooler host")
    ca = CONFIG.with_name("supabase-ca.crt")
    return sa.URL.create(
        "postgresql+psycopg",
        username=f"{role}.{ref}",
        password=password,
        host=host,
        port=5432,
        database="postgres",
        query={
            "sslmode": "verify-full",
            "sslrootcert": str(ca.resolve()) if ca.is_file() else certifi.where(),
            "connect_timeout": "10",
        },
    )


def migrate(owner: sa.URL) -> None:
    previous = os.environ.get("LEDGERFLOW_MIGRATION_URL")
    os.environ["LEDGERFLOW_MIGRATION_URL"] = owner.render_as_string(hide_password=False)
    try:
        command.upgrade(Config("alembic.ini"), "0013_recovery")
    finally:
        if previous is None:
            os.environ.pop("LEDGERFLOW_MIGRATION_URL", None)
        else:
            os.environ["LEDGERFLOW_MIGRATION_URL"] = previous


def upgrade(owner: sa.URL) -> None:
    engine = sa.create_engine(owner, poolclass=sa.pool.NullPool, hide_parameters=True)
    with engine.connect() as conn:
        if conn.scalar(sa.text("SELECT version_num FROM ledgerflow.alembic_version")) not in (
            "0002_memberships",
            "0003_workspaces",
            "0004_documents",
            "0005_procurement",
            "0006_document_audit",
            "0007_import_batches",
            "0008_policies",
            "0009_reviews",
            "0010_jobs",
            "0011_worker",
            "0012_heartbeats",
            "0013_recovery",
        ):
            raise RuntimeError("Expected LF-004A setup first")
    migrate(owner)
    with engine.begin() as conn:
        grant_runtime(conn, ROLE)
    print("Recovery schema ready (0013_recovery).")


def provision(owner: sa.URL) -> None:
    engine = sa.create_engine(owner, poolclass=sa.pool.NullPool, hide_parameters=True)
    with engine.connect() as conn:
        if conn.scalar(sa.text("SELECT current_user")) != "postgres":
            raise RuntimeError("Unexpected migration login")
        exists = conn.scalar(
            sa.text("SELECT EXISTS(SELECT FROM pg_roles WHERE rolname='lf_runtime')")
        )
        if exists:
            raise RuntimeError("Existing lf_runtime found. Check ownership before manual setup.")
    password = getpass("Choose a NEW lf_runtime password (save in your password manager): ")
    if len(password) < 20 or password == owner.password or password != getpass("Repeat it: "):
        raise ValueError("Use a distinct matching password of at least 20 characters")
    migrate(owner)
    with engine.begin() as conn:
        pg = conn.connection.driver_connection.pgconn
        verifier = pg.encrypt_password(password.encode(), ROLE.encode(), b"scram-sha-256")
        stmt = sql.SQL("CREATE ROLE lf_runtime LOGIN NOINHERIT PASSWORD {}").format(
            sql.Literal(verifier.decode())
        )
        conn.exec_driver_sql(stmt.as_string())
        grant_runtime(conn, ROLE)
    print("Migration and grants committed. Checking restricted access...")
    runtime = owner.set(
        username=owner.username.replace("postgres.", "lf_runtime."), password=password
    )
    create_app(engine=sa.create_engine(runtime, hide_parameters=True))
    print("Runtime RLS checks passed.")


def setup_cleanup(owner: sa.URL) -> None:
    password = getpass("Choose a NEW lf_cleanup password (save privately): ")
    if len(password) < 20 or password == owner.password or password != getpass("Repeat it: "):
        raise ValueError("Use a distinct matching password of at least 20 characters")
    with sa.create_engine(owner, hide_parameters=True).begin() as conn:
        if (
            conn.scalar(sa.text("SELECT version_num FROM ledgerflow.alembic_version"))
            != "0013_recovery"
        ):
            raise RuntimeError("Upgrade the database before enabling cleanup")
        if conn.scalar(sa.text("SELECT EXISTS(SELECT FROM pg_roles WHERE rolname='lf_cleanup')")):
            raise RuntimeError("Existing maintenance login found. Review its grants separately.")
        pg = conn.connection.driver_connection.pgconn
        verifier = pg.encrypt_password(password.encode(), b"lf_cleanup", b"scram-sha-256")
        stmt = sql.SQL("CREATE ROLE lf_cleanup LOGIN NOINHERIT PASSWORD {}").format(
            sql.Literal(verifier.decode())
        )
        conn.exec_driver_sql(stmt.as_string())
        grant_cleanup(conn)
    print("Restricted maintenance login created.")


def grant_cleanup(conn: sa.Connection) -> None:
    conn.exec_driver_sql("GRANT USAGE ON SCHEMA ledgerflow TO lf_cleanup")
    conn.exec_driver_sql("GRANT EXECUTE ON FUNCTION ledgerflow.my_roles() TO lf_cleanup")
    conn.exec_driver_sql(
        "GRANT EXECUTE ON FUNCTION ledgerflow.submitted_invoice(uuid) TO lf_cleanup"
    )
    conn.exec_driver_sql(
        "GRANT SELECT (organization_id,id,creator,expires_at,job_id,cleaned), UPDATE (cleaned) ON ledgerflow.documents TO lf_cleanup"
    )
    conn.exec_driver_sql("GRANT INSERT ON ledgerflow.document_events TO lf_cleanup")


def enroll(owner: sa.URL) -> None:
    admin = UUID(input("Confirmed Supabase user UUID acting as operator and first admin: ").strip())
    with sa.create_engine(owner, hide_parameters=True).begin() as conn:
        if not conn.scalar(
            sa.text(
                "SELECT EXISTS(SELECT FROM auth.users WHERE id=:id AND email_confirmed_at IS NOT NULL "
                "AND NOT is_anonymous AND deleted_at IS NULL)"
            ),
            {"id": admin},
        ):
            raise ValueError("Confirmed user missing")
        conn.execute(sa.text("LOCK TABLE ledgerflow.organizations IN SHARE ROW EXCLUSIVE MODE"))
        if conn.scalar(sa.text("SELECT EXISTS(SELECT FROM ledgerflow.organizations)")):
            raise RuntimeError("Already initialized. Use the existing organization.")
        org = bootstrap(conn, "Atlas Demo", admin, admin)
    print("Atlas Demo workspace ID:", org)


def smoke(engine: sa.Engine, issuer: str, key: str) -> None:
    org = UUID(input("Atlas Demo workspace ID: ").strip())
    with TestClient(create_app(engine=engine)) as api:
        path = f"/api/v2/orgs/{org}"
        if api.get(path).status_code != 401:
            raise RuntimeError("Expected 401 without a login")
        for expected in (200, 404):
            label = "Atlas admin" if expected == 200 else "unrelated second user"
            email = input(f"Email for {label}: ").strip()
            result = httpx.post(
                issuer + "/token?grant_type=password",
                headers={"apikey": key},
                json={"email": email, "password": getpass("Test user password: ")},
                timeout=15,
            )
            result.raise_for_status()
            token = result.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}
            try:
                actor = TokenVerifier(issuer).verify(token)
                response = api.get(path, headers=headers)
                if response.status_code != expected:
                    raise RuntimeError(f"Expected {expected}, got {response.status_code}")
                if expected == 200 and (
                    response.json()["user_id"] != str(actor)
                    or "admin" not in response.json()["roles"]
                ):
                    raise RuntimeError("Unexpected admin identity")
                print(label, expected, "OK")
            finally:
                httpx.post(
                    issuer + "/logout?scope=local", headers={**headers, "apikey": key}
                ).raise_for_status()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=[
            "check",
            "setup",
            "upgrade",
            "enroll",
            "smoke",
            "serve",
            "serve-storage",
            "cleanup",
            "setup-cleanup",
            "cleanup-watch",
            "recover-watch",
        ],
    )
    parser.add_argument(
        "--pair-worker", action="store_true", help="Choose a worker workspace after upgrading"
    )
    args = parser.parse_args()
    action = args.action
    if args.pair_worker and action != "upgrade":
        parser.error("--pair-worker requires upgrade")
    config = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    ref, key = config["ref"], config["publishable_key"]
    if not re.fullmatch(r"[a-z0-9]{20}", ref) or not key.startswith("sb_publishable_"):
        raise ValueError("Check local public configuration")
    issuer = f"https://{ref}.supabase.co/auth/v1"
    os.environ["LEDGERFLOW_JWT_ISSUER"] = issuer
    httpx.get(issuer + "/settings", headers={"apikey": key}, timeout=15).raise_for_status()
    keys = TokenVerifier(issuer).jwks.get_signing_keys()
    if not any(k.algorithm_name in {"ES256", "RS256"} for k in keys):
        raise RuntimeError("No compatible signing key")
    print("Publishable key accepted and compatible signing key found for", ref)
    if action == "check":
        return
    host = config.get("host") or input("Session pooler hostname only: ").strip()
    storage = None
    if action in ("serve-storage", "cleanup", "cleanup-watch"):
        storage = Supabase(ref, getpass("Storage secret (sb_secret_...): "))
        storage.check()
        print("Private bucket configuration verified.")
    if action == "cleanup-watch" and storage:
        if input(f"Type {ref} to remove expired, unfinished uploads hourly: ").strip() != ref:
            return
        login = database_url(ref, host, "lf_cleanup", getpass("lf_cleanup password: "))
        engine = sa.create_engine(login, hide_parameters=True, poolclass=sa.pool.NullPool)
        while True:
            try:
                storage.check()
                print("Abandoned uploads cleared:", cleanup(engine, storage), flush=True)
            except (sa.exc.SQLAlchemyError, httpx.HTTPError):
                print(
                    "Cleanup failed. Check connectivity and grants. Retrying next hour.", flush=True
                )
            time.sleep(3600)
    if action in ("setup", "upgrade", "enroll", "cleanup", "setup-cleanup"):
        if input(f"Type {ref} to confirm development database changes: ").strip() != ref:
            return
        owner = database_url(ref, host, "postgres", getpass("Supabase database password: "))
        if action == "cleanup" and storage:
            print(
                "Abandoned uploads cleared:",
                cleanup(sa.create_engine(owner, hide_parameters=True), storage),
            )
            return
        {"setup": provision, "upgrade": upgrade, "enroll": enroll, "setup-cleanup": setup_cleanup}[
            action
        ](owner)
        if args.pair_worker:
            with sa.create_engine(
                owner, hide_parameters=True, poolclass=sa.pool.NullPool
            ).connect() as conn:
                choices = (
                    conn.execute(
                        sa.text("SELECT id,name FROM ledgerflow.organizations ORDER BY name,id")
                    )
                    .tuples()
                    .all()
                )
            pair_workspace(choices)
        return
    url = database_url(ref, host, ROLE, getpass("lf_runtime password: "))
    engine = runtime_engine(url)
    if action == "recover-watch":
        config = WorkerConfig.model_validate_json(Path(".venv/ledgerflow-worker.json").read_bytes())
        print("Checking for abandoned work every 30 seconds in", config.organization_id)
        while True:
            try:
                with engine.begin() as conn:
                    count = conn.scalar(
                        sa.text("SELECT ledgerflow.recover_jobs(:org)"),
                        {"org": config.organization_id},
                    )
                if count:
                    print("Recovered jobs:", count, flush=True)
            except sa.exc.SQLAlchemyError:
                print("Recovery unavailable. Check migration and connectivity.", flush=True)
            time.sleep(30)
    if action == "smoke":
        smoke(engine, issuer, key)
    else:
        import uvicorn

        config_path = Path(".venv/ledgerflow-worker.json")
        worker = None
        if storage and config_path.is_file():
            worker = WorkerConfig.model_validate_json(config_path.read_bytes())
            print("Worker enabled for workspace", worker.organization_id)
        uvicorn.run(
            create_app(engine=engine, storage=storage, worker=worker), host="127.0.0.1", port=8001
        )


if __name__ == "__main__":
    try:
        main()
    except (sa.exc.SQLAlchemyError, httpx.HTTPError) as exc:
        raise SystemExit(
            f"{type(exc).__name__}: check connectivity, credentials and project settings"
        ) from None
