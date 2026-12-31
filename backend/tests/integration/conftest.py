"""Shared disposable PostgreSQL test database."""

import os
from collections.abc import Iterator
from uuid import uuid4

import psycopg
import pytest
import sqlalchemy as sa
from psycopg import sql
from sqlalchemy.engine import make_url


@pytest.fixture
def fresh_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[sa.Engine]:
    value = os.environ.get("LEDGERFLOW_TEST_ADMIN_URL")
    if not value:
        pytest.skip("Set LEDGERFLOW_TEST_ADMIN_URL to run the disposable Postgres rehearsal")
    url = make_url(value)
    if (
        url.host not in {"localhost", "127.0.0.1", "::1"}
        or url.query
        or url.database != "postgres"
        or url.drivername != "postgresql"
    ):
        pytest.fail("Use a local postgresql:// admin URL ending in /postgres without options")
    name = "lf_test_" + uuid4().hex
    target = url.set(database=name, drivername="postgresql+psycopg")
    monkeypatch.setenv("LEDGERFLOW_MIGRATION_URL", target.render_as_string(hide_password=False))
    with psycopg.connect(value, autocommit=True, connect_timeout=5) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            engine = sa.create_engine(target, poolclass=sa.pool.NullPool)
            yield engine
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
