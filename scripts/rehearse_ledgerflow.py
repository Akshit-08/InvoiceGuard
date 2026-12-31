"""Local Docker-only shadow import and recovery drill. Never target the hosted project."""

import argparse
import hashlib
import os
import shutil
import sqlite3
import subprocess
from collections import Counter
from collections.abc import Iterator
from contextlib import closing, contextmanager
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4, uuid5

import psycopg
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy.engine import make_url

from scripts.bootstrap_ledgerflow_org import bootstrap


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def amount(value: float | None, currency: str) -> Decimal | None:
    if value is None or currency != "INR":
        return None
    result = Decimal(str(value))
    if (
        not result.is_finite()
        or not 0 <= result < 10**14
        or result != result.quantize(Decimal("0.01"))
    ):
        return None
    return result


@contextmanager
def scratch(admin: psycopg.Connection) -> Iterator[str]:
    name = "lf_drill_" + uuid4().hex
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield name
    finally:
        admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


def snapshot(root: Path, backup: Path) -> list[tuple[str, str, str, Decimal | None]]:
    db = root / "data/invoiceguard.db"
    with (
        closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(backup / "source.sqlite")) as copy,
    ):
        source.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise RuntimeError("SQLite integrity check failed")
        print(
            "Legacy foreign-key violations",
            len(copy.execute("PRAGMA foreign_key_check").fetchall()),
        )
        rows = copy.execute(
            "SELECT id,content_hash,currency,grand_total FROM invoices ORDER BY id"
        ).fetchall()
    wanted = {item[1] for item in rows}
    for folder in ["uploads", "samples", "synthetic"]:
        base = root / "data" / folder
        for path in base.rglob("*"):
            if (
                path.suffix.lower() not in {".pdf", ".jpeg", ".jpg", ".png"}
                or not path.is_file()
                or not path.resolve().is_relative_to(base.resolve())
            ):
                continue
            sha = digest(path)
            if sha in wanted and not (backup / sha).exists():
                shutil.copyfile(path, backup / sha)
                if digest(backup / sha) != sha:
                    raise RuntimeError("Source changed while copying")
    return [(key, sha, currency, amount(total, currency)) for key, sha, currency, total in rows]


def drill(root: Path, container: str, backup: Path) -> None:
    url = make_url(os.environ["LEDGERFLOW_TEST_ADMIN_URL"])
    if (
        url.host != "127.0.0.1"
        or url.database != "postgres"
        or url.query
        or url.username != "lf_admin"
        or url.drivername != "postgresql"
    ):
        raise ValueError("Use the isolated loopback Compose test administrator")
    backup.mkdir(mode=0o700, parents=True, exist_ok=False)
    rows = snapshot(root, backup)
    fixture = root / "data/samples/ledgerflow/atlas-INV-49.pdf"
    fixture_hash = digest(fixture)
    shutil.copyfile(fixture, backup / fixture_hash)
    with (
        psycopg.connect(os.environ["LEDGERFLOW_TEST_ADMIN_URL"], autocommit=True) as admin,
        scratch(admin) as src,
        scratch(admin) as dst,
    ):

        def connect(name: str) -> sa.Engine:
            return sa.create_engine(
                url.set(database=name, drivername="postgresql+psycopg"),
                poolclass=sa.pool.NullPool,
                hide_parameters=True,
            )

        def migrate(name: str, version: str) -> None:
            os.environ["LEDGERFLOW_MIGRATION_URL"] = url.set(database=name).render_as_string(
                hide_password=False
            )
            command.upgrade(Config("alembic.ini"), version)

        migrate(src, "0005_procurement")
        source = connect(src)
        with source.begin() as conn:
            actor = uuid4()
            org = bootstrap(conn, "Legacy rehearsal only", actor, actor)
            conn.exec_driver_sql("""CREATE TABLE ledgerflow.shadow_import (
              organization_id uuid REFERENCES ledgerflow.organizations(id), stable_id uuid,
              digest text, total numeric(16,2), outcome text NOT NULL, PRIMARY KEY(organization_id,stable_id))""")
            conn.exec_driver_sql("ALTER TABLE ledgerflow.shadow_import ENABLE ROW LEVEL SECURITY")

            def stage(key: str, sha: str, total: Decimal | None, owned: bool) -> None:
                valid = (
                    len(sha) == 64
                    and set(sha) <= set("0123456789abcdef")
                    and (backup / sha).is_file()
                )
                state = (
                    "missing_file"
                    if not valid
                    else "invalid_amount"
                    if total is None
                    else "unmapped"
                    if not owned
                    else "verified"
                )
                conn.execute(
                    sa.text("""INSERT INTO ledgerflow.shadow_import VALUES (:org,:key,:sha,:total,:state)
                ON CONFLICT DO NOTHING"""),
                    {
                        "org": org,
                        "key": uuid5(org, key),
                        "sha": sha if valid else None,
                        "total": total,
                        "state": state,
                    },
                )

            for _ in range(2):
                stage("fixture:atlas", fixture_hash, Decimal("52000.00"), True)
                for key, sha, _, total in rows:
                    # No ownership evidence in v1. Keep every legacy row quarantined.
                    stage("legacy:" + key, sha, total, False)
            before = manifest(conn, org)
            expected = Decimal("52000.00") + sum(
                total for _, _, _, total in rows if total is not None
            )
            if (
                len(before) != len(rows) + 1
                or sum(row.total for row in before if row.total is not None) != expected
            ):
                raise RuntimeError("Reconciliation failed")
            print(
                "Source rows",
                len(rows),
                "plus one fixture. Outcomes",
                dict(Counter(row.outcome for row in before)),
            )
        docker = ["docker", "exec", "-i", container]
        archive = subprocess.run(
            [*docker, "pg_dump", "-U", "lf_admin", "-Fc", src], check=True, capture_output=True
        ).stdout
        subprocess.run(
            [*docker, "pg_restore", "-U", "lf_admin", "--exit-on-error", "-d", dst],
            input=archive,
            check=True,
        )
        migrate(dst, "head")
        with connect(dst).connect() as conn:
            after = manifest(conn, org)
            if (
                before != after
                or conn.scalar(sa.text("SELECT count(*) FROM ledgerflow.membership_events")) != 1
            ):
                raise RuntimeError("Restored rows differ")
            restored = backup / "restore"
            restored.mkdir()
            for row in after:
                if row.digest:
                    shutil.copyfile(backup / row.digest, restored / row.digest)
                    if digest(restored / row.digest) != row.digest:
                        raise RuntimeError("Restored document differs")
            print(
                "Verified stable IDs, repeat import, amounts, hashes, audit history and restored upgrade."
            )


def manifest(conn: sa.Connection, org: UUID) -> list[sa.Row]:
    return list(
        conn.execute(
            sa.text(
                "SELECT * FROM ledgerflow.shadow_import WHERE organization_id=:org ORDER BY stable_id"
            ),
            {"org": org},
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--container", default="ledgerflow-db-1")
    args = parser.parse_args()
    drill(args.root, args.container, args.root / ".venv" / ("rehearsal-" + uuid4().hex))
