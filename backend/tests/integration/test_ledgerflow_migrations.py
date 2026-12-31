"""Rehearse against a unique database on a local PostgreSQL test server."""

from pathlib import Path
from uuid import UUID

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from backend.app.modules.identity.models import Organization


def test_upgrade_rollback_reapply(fresh_database: sa.Engine) -> None:
    cfg = Config(str(Path(__file__).resolve().parents[3] / "alembic.ini"))
    with fresh_database.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE public.unrelated (id integer)")
        conn.exec_driver_sql("INSERT INTO public.unrelated VALUES (42)")

    command.upgrade(cfg, "head")
    command.upgrade(cfg, "head")
    command.check(cfg)
    command.downgrade(cfg, "base")
    with fresh_database.connect() as conn:
        assert not sa.inspect(conn).has_table("organizations", schema="ledgerflow")
        assert (
            conn.exec_driver_sql("SELECT count(*) FROM ledgerflow.alembic_version").scalar_one()
            == 0
        )
        assert conn.exec_driver_sql("SELECT id FROM public.unrelated").scalar_one() == 42
    command.upgrade(cfg, "head")
    command.check(cfg)
    with fresh_database.begin() as conn:
        assert conn.exec_driver_sql(
            "SELECT relrowsecurity FROM pg_class WHERE oid='ledgerflow.organizations'::regclass"
        ).scalar_one()
        before = conn.exec_driver_sql(
            "SELECT version_num FROM ledgerflow.alembic_version"
        ).scalar_one()
        ids = []
        for name in ("Atlas Technologies", "Birch Industries"):
            key, created = conn.execute(
                sa.insert(Organization)
                .values(name=name)
                .returning(Organization.id, Organization.created_at)
            ).one()
            assert isinstance(key, UUID) and created.tzinfo
            ids.append(key)
        assert ids[0] != ids[1]
    with pytest.raises(sa.exc.IntegrityError), fresh_database.begin() as conn:
        conn.execute(sa.insert(Organization).values(name="  "))
    with pytest.raises(sa.exc.DBAPIError, match="Refusing to drop nonempty"):
        command.downgrade(cfg, "base")
    with fresh_database.connect() as conn:
        assert set(conn.scalars(sa.select(Organization.id))) == set(ids)
        assert (
            conn.exec_driver_sql("SELECT version_num FROM ledgerflow.alembic_version").scalar_one()
            == before
        )
