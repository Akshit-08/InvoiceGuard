"""The migration CLI must never inherit the legacy database or ML stack."""

from io import StringIO
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from backend.app.core.ledgerflow_db import migration_url


@pytest.mark.parametrize(
    "invalid", ["", "sqlite:///legacy.db", "postgresql://localhost/", "broken"]
)
def test_reject_implicit_or_wrong_database(monkeypatch: pytest.MonkeyPatch, invalid: str) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite:///legacy.db")
    monkeypatch.setenv("LEDGERFLOW_MIGRATION_URL", invalid)
    with pytest.raises(ValueError, match="LEDGERFLOW_MIGRATION_URL"):
        migration_url()


def test_psycopg_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEDGERFLOW_MIGRATION_URL", "postgresql://owner:p%25ss@localhost/lf")
    url = migration_url()
    assert url.drivername == "postgresql+psycopg"
    assert url.password == "p%ss"
    assert url.database == "lf"


def test_offline_sql_has_no_sqlite_side_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy = tmp_path / "legacy.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{legacy.as_posix()}")
    monkeypatch.delenv("LEDGERFLOW_MIGRATION_URL", raising=False)
    config = Path(__file__).resolve().parents[3] / "alembic.ini"
    buffer = StringIO()
    command.upgrade(Config(str(config), output_buffer=buffer), "head", sql=True)
    sql = buffer.getvalue()
    assert "CREATE TABLE ledgerflow.organizations" in sql
    assert "CREATE TABLE ledgerflow.alembic_version" in sql
    assert "invoices" not in sql
    assert not legacy.exists()
