"""Offline checks for the opt-in Supabase helper."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.engine import make_url

from scripts import ledgerflow_supabase as lf

HOST = "aws-0-example.pooler.supabase.com"
REF = "a" * 20


def test_pooler_url() -> None:
    url = lf.database_url(REF, HOST, lf.ROLE, "example:/@#%")
    assert url.username == f"lf_runtime.{REF}"
    assert url.port == 5432 and url.query["sslmode"] == "verify-full"
    assert make_url(url.render_as_string(hide_password=False)) == url


@pytest.mark.parametrize("host", ["localhost", HOST + ".example.org", HOST + ":6543", "x@" + HOST])
def test_invalid_host(host: str) -> None:
    with pytest.raises(ValueError):
        lf.database_url(REF, host, lf.ROLE, "example")


def test_existing_role_blocks_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value.scalar.side_effect = ["postgres", True]
    monkeypatch.setattr(lf.sa, "create_engine", lambda *args, **kwargs: engine)
    upgrade = MagicMock()
    monkeypatch.setattr(lf.command, "upgrade", upgrade)
    with pytest.raises(RuntimeError, match="Existing"):
        lf.provision(lf.database_url(REF, HOST, "postgres", "example"))
    upgrade.assert_not_called()


def test_smoke_requires_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    org, actor = uuid4(), uuid4()
    answers = iter([str(org), "admin@example.org", "second@example.org"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(lf, "getpass", lambda _: "example")
    monkeypatch.setattr(lf, "create_app", MagicMock())
    monkeypatch.setattr(lf.TokenVerifier, "verify", lambda *_: actor)
    client = MagicMock()
    monkeypatch.setattr(lf, "TestClient", client)
    success = MagicMock(status_code=200)
    success.json.return_value = {"user_id": str(actor), "roles": ["admin"]}
    client.return_value.__enter__.return_value.get.side_effect = [
        MagicMock(status_code=401),
        success,
        success,
    ]
    post = MagicMock()
    post.return_value.json.return_value = {"access_token": "test"}
    monkeypatch.setattr(lf.httpx, "post", post)
    with pytest.raises(RuntimeError, match="Expected 404"):
        lf.smoke(MagicMock(), "https://example.org/auth/v1", "example")
    assert post.call_count == 4


def test_project_certificate(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lf, "CONFIG", tmp_path / "lf004a.json")
    ca = tmp_path / "supabase-ca.crt"
    ca.touch()
    url = lf.database_url(REF, HOST, lf.ROLE, "example")
    assert url.query["sslrootcert"] == str(ca.resolve())
    assert url.query["sslmode"] == "verify-full"
