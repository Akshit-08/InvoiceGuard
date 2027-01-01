"""Signed offline identities and actual PostgreSQL policies, with one pooled connection."""

import csv
import hashlib
import io
import json
import secrets
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy.orm import Session

from backend.app.ledgerflow import create_app
from backend.app.modules.documents.cleanup import cleanup
from backend.app.modules.documents.models import Document
from backend.app.modules.documents.storage import Filesystem
from backend.app.modules.identity.access import TokenVerifier, bind_context
from backend.app.modules.identity.models import Membership, Organization
from scripts.bootstrap_ledgerflow_org import bootstrap
from scripts.grant_ledgerflow_runtime import grant_runtime

ISSUER = "https://fixture.invalid/auth/v1"
PRIVATE = ec.generate_private_key(ec.SECP256R1())
ATLAS, BIRCH, ALICE, BOB, BOTH, AUDITOR = (uuid4() for _ in range(6))
A, B = (f"/api/v2/orgs/{org}" for org in (ATLAS, BIRCH))


def headers(user: UUID, **extra: object) -> dict[str, str]:
    payload = {
        "sub": str(user),
        "iss": ISSUER,
        "exp": int(time.time()) + 600,
        "role": "authenticated",
        "aud": "authenticated",
    }
    token = jwt.encode(payload | extra, PRIVATE, algorithm="ES256", headers={"kid": "fixture"})
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": str(uuid4())}


@pytest.fixture
def runtime(fresh_database: sa.Engine, request: pytest.FixtureRequest) -> Iterator[sa.Engine]:
    command.upgrade(Config(str(Path(__file__).resolve().parents[3] / "alembic.ini")), "head")
    login = "lf_test_" + uuid4().hex
    password = secrets.token_hex(24)
    with fresh_database.begin() as conn:
        conn.exec_driver_sql(f"CREATE ROLE {login} LOGIN PASSWORD '{password}'")
        grant_runtime(conn, login)
        for org, name in [(ATLAS, "Atlas"), (BIRCH, "Birch")]:
            conn.execute(sa.insert(Organization).values(id=org, name=name))
        for org, user, role in [
            (ATLAS, ALICE, "admin"),
            (BIRCH, BOB, "admin"),
            (ATLAS, BOTH, "buyer"),
            (BIRCH, BOTH, "manager"),
            (ATLAS, AUDITOR, "auditor"),
        ]:
            conn.execute(
                sa.text(
                    "SELECT set_config('lf.actor',:actor,true),set_config('lf.request_key',:key,true),set_config('lf.reason','bootstrap',true)"
                ),
                {"actor": str(user), "key": str(uuid4())},
            )
            conn.execute(
                sa.insert(Membership).values(organization_id=org, user_id=user, roles=[role])
            )
    engine = sa.create_engine(
        fresh_database.url.set(username=login, password=password),
        pool_size=getattr(request, "param", 1),
        max_overflow=0,
    )
    try:
        yield engine
    finally:
        engine.dispose()
        with fresh_database.begin() as conn:
            conn.exec_driver_sql(f"DROP OWNED BY {login}")
            conn.exec_driver_sql(f"DROP ROLE {login}")


@pytest.fixture
def client(
    tmp_path: Path, runtime: sa.Engine, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    verifier = TokenVerifier(ISSUER)
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(PRIVATE.public_key()))
    monkeypatch.setattr(
        verifier.jwks,
        "fetch_data",
        lambda: {"keys": [public | {"kid": "fixture", "alg": "ES256", "use": "sig"}]},
    )
    with TestClient(create_app(runtime, verifier, Filesystem(tmp_path))) as test_client:
        yield test_client


def test_bootstrap_and_protected_rollback(
    runtime: sa.Engine, fresh_database: sa.Engine, client: TestClient
) -> None:
    with fresh_database.begin() as conn:
        org = bootstrap(conn, "First workspace", ALICE, BOB)
    url = f"/api/v2/orgs/{org}"
    assert client.get(url, headers=headers(ALICE)).json()["roles"] == ["admin"]
    assert client.get(url, headers=headers(BOB)).status_code == 404
    history = client.get(url + "/membership-events", headers=headers(ALICE)).json()
    assert history[0]["actor_id"] == str(BOB)
    cfg = Config(str(Path(__file__).resolve().parents[3] / "alembic.ini"))
    with pytest.raises(sa.exc.DBAPIError, match="Refusing to drop nonempty membership history"):
        command.downgrade(cfg, "0001_organizations")
    assert client.get(url, headers=headers(ALICE)).status_code == 200


def test_real_rls_and_pool_cleanup(runtime: sa.Engine, fresh_database: sa.Engine) -> None:
    with pytest.raises(RuntimeError, match="restricted"):
        create_app(fresh_database, TokenVerifier(ISSUER))
    for org, user, expected in [
        (ATLAS, ALICE, ["Atlas"]),
        (BIRCH, ALICE, []),
        (BIRCH, BOB, ["Birch"]),
    ]:
        with Session(runtime) as db, db.begin():
            assert list(db.scalars(sa.select(Organization.name))) == []
            assert list(db.scalars(sa.select(Membership.user_id))) == []
            bind_context(db, org, user)
            assert list(db.scalars(sa.select(Organization.name))) == expected
            assert (
                db.execute(
                    sa.update(Membership)
                    .where(Membership.organization_id != org)
                    .values(active=False)
                ).rowcount
                == 0
            )
    with pytest.raises(sa.exc.ProgrammingError), Session(runtime) as db, db.begin():
        bind_context(db, ATLAS, ALICE)
        db.execute(
            sa.insert(Membership).values(organization_id=BIRCH, user_id=uuid4(), roles=["admin"])
        )
    with Session(runtime) as db, db.begin():
        assert list(db.scalars(sa.select(Organization.name))) == []
        bind_context(db, ATLAS, BOTH)
        assert db.execute(sa.update(Membership).values(roles=["admin"])).rowcount == 0
    with pytest.raises(sa.exc.ProgrammingError), runtime.begin() as conn:
        conn.exec_driver_sql("DELETE FROM ledgerflow.membership_events")


def test_tokens_and_workspace_scoping(client: TestClient) -> None:
    forged = jwt.encode(
        {
            "sub": str(ALICE),
            "iss": ISSUER,
            "aud": "authenticated",
            "exp": int(time.time()) + 600,
            "role": "authenticated",
        },
        ec.generate_private_key(ec.SECP256R1()),
        algorithm="ES256",
        headers={"kid": "fixture"},
    )
    for auth in [
        {},
        {"Authorization": "Bearer invalid"},
        {"Authorization": "Bearer " + forged},
        headers(ALICE, iss="wrong"),
        headers(ALICE, aud="other"),
        headers(ALICE, exp=10),
        headers(ALICE, role="service_role"),
        headers(ALICE, is_anonymous=True),
        headers(ALICE, sub="invalid"),
    ]:
        result = client.get(A, headers=auth)
        assert result.status_code == 401 and result.json()["error"]["code"] == "UNAUTHENTICATED"
    assert client.get(A, headers=headers(BOB)).status_code == 404
    assert client.get(B + "/members", headers=headers(ALICE)).status_code == 404
    assert client.get(A + "/members", headers=headers(BOTH, roles=["admin"])).status_code == 403
    assert client.get(A + "/members", headers=headers(AUDITOR)).status_code == 403
    assert client.get(A + "/membership-events", headers=headers(AUDITOR)).status_code == 200
    assert client.get(A, headers=headers(BOTH)).json()["permissions"] == ["orders.submit"]
    assert client.get(B, headers=headers(BOTH)).json()["permissions"] == [
        "approvals.ordinary",
        "orders.approve",
    ]
    assert "approvals.ordinary" not in client.get(A, headers=headers(ALICE)).json()["permissions"]
    assert client.get("/api/v1/invoices", headers=headers(ALICE)).status_code == 404


def test_grant_revoke_replay_and_identity(client: TestClient) -> None:
    target = uuid4()
    url = f"{A}/members/{target}"
    admin = headers(ALICE)
    user = headers(target)
    change = {
        "active": True,
        "roles": ["buyer", "accountant"],
        "expected_revision": 0,
        "reason": "onboarding",
    }
    assert client.put(url, json=change | {"actor_id": str(BOB)}, headers=admin).status_code == 422
    assert client.put(url, json=change, headers=headers(BOTH)).status_code == 403
    assert client.put(f"{A}/members/{ALICE}", json=change, headers=admin).status_code == 403
    assert client.put(f"{B}/members/{target}", json=change, headers=admin).status_code == 404
    assert client.get(A, headers=user).status_code == 404
    result = client.put(url, json=change, headers=admin)
    assert result.status_code == 200 and result.json()["revision"] == 1
    assert client.put(url, json=change, headers=admin).json() == result.json()
    assert client.put(url, json=change | {"reason": "changed"}, headers=admin).status_code == 409
    assert client.put(url, json=change, headers=headers(ALICE)).status_code == 409
    assert client.get(A, headers=user).status_code == 200
    assert client.get(B, headers=user).status_code == 404
    revoke = change | {"active": False, "expected_revision": 1, "reason": "offboarding"}
    assert client.put(url, json=revoke, headers=headers(ALICE)).status_code == 200
    assert client.get(A, headers=user).status_code == 404
    assert client.put(url, json=change, headers=admin).json() == result.json()
    assert client.get(A, headers=user).status_code == 404
    assert client.get("/api/v2/me/workspaces", headers=user).json() == []
    history = client.get(A + "/membership-events", headers=admin).json()
    events = [e for e in history if e["user_id"] == str(target)]
    assert len(events) == 2
    assert {event["actor_id"] for event in events} == {str(ALICE)}
    assert not any(
        e["user_id"] == str(target)
        for e in client.get(B + "/membership-events", headers=headers(BOB)).json()
    )


def test_discovery(client: TestClient, runtime: sa.Engine) -> None:
    path = "/api/v2/me/workspaces"
    atlas = {"id": str(ATLAS), "name": "Atlas"}
    birch = {"id": str(BIRCH), "name": "Birch"}
    assert client.get(path).status_code == 401
    for actor, expected in [
        (BOTH, [atlas, birch]),
        (ALICE, [atlas]),
        (BOB, [birch]),
        (uuid4(), []),
    ]:
        assert client.get(path + "?actor=" + str(BOTH), headers=headers(actor)).json() == expected
    with runtime.connect() as conn:
        assert conn.execute(sa.text("SELECT * FROM ledgerflow.my_workspaces()")).all() == []


def test_private_storage(
    client: TestClient, tmp_path: Path, runtime: sa.Engine, fresh_database: sa.Engine
) -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (5, 5)).save(buffer, "PNG")
    data = buffer.getvalue()
    api = A + "/documents"
    admin = headers(ALICE)
    body = {
        "name": "example.png",
        "mime": "image/png",
        "digest": hashlib.sha256(data).hexdigest(),
        "size": len(data),
    }
    assert client.post(api, json=body, headers=headers(AUDITOR)).status_code == 403
    assert (
        client.post(api, json=body | {"name": "../example.png"}, headers=admin).status_code == 422
    )
    assert client.post(api, json=body | {"size": 10000001}, headers=admin).status_code == 422
    res = client.post(api, json=body, headers=admin)
    assert res.status_code == 201, res.text
    doc = res.json()["id"]
    assert client.post(api, json=body, headers=admin).json()["id"] == doc
    assert client.post(api, json=body | {"name": "other.png"}, headers=admin).status_code == 409
    url = api + "/" + doc
    finalize = url + "/finalize"
    download = url + "/download"
    assert client.post(finalize, headers=admin).status_code == 409
    store = Filesystem(tmp_path)
    key = f"{ATLAS}/{doc}"
    store.put(key, data)
    assert client.get(download, headers=admin).status_code == 404
    assert client.post(finalize, headers=headers(BOB)).status_code == 404
    result = client.post(finalize, headers=admin)
    assert result.status_code == 202, result.text
    assert result.json()["job_id"] and client.post(finalize, headers=admin).json() == result.json()
    assert client.get(api, headers=admin).json() == [result.json()]
    fetched = client.get(download, headers=headers(AUDITOR))
    assert fetched.content == data
    trail = client.get(A + "/audit.csv", headers=headers(AUDITOR))
    assert trail.status_code == 200
    assert fetched.headers["X-Request-ID"] in trail.text
    for event in ["reserved", "verified", "download_authorized"]:
        assert trail.text.count("document." + event) == 1
    assert "example.png" not in trail.text
    assert client.get(A + "/audit.csv", headers=headers(BOB)).status_code == 404
    assert client.get(A + "/audit.csv", headers=headers(BOTH)).status_code == 403
    assert doc not in client.get(B + "/audit.csv", headers=headers(BOB)).text
    assert client.get(download).status_code == 401
    assert client.get(download, headers=headers(BOB)).status_code == 404
    assert client.get(download.replace(A, B), headers=headers(BOB)).status_code == 404
    with Session(runtime) as db:
        assert not db.scalar(sa.select(Document))
        bind_context(db, BIRCH, BOB)
        assert not db.scalar(sa.select(Document))
    (tmp_path / key).write_bytes(b"x" * len(data))
    assert client.get(download, headers=admin).status_code == 409
    cfg = Config(str(Path(__file__).resolve().parents[3] / "alembic.ini"))
    with pytest.raises(sa.exc.DBAPIError, match="nonempty document history"):
        command.downgrade(cfg, "0003_workspaces")


def test_invalid_and_expired_document(
    client: TestClient, tmp_path: Path, fresh_database: sa.Engine
) -> None:
    data = b"not a real pdf"
    admin = headers(ALICE)
    body = {
        "name": "bad.pdf",
        "mime": "application/pdf",
        "digest": hashlib.sha256(data).hexdigest(),
        "size": len(data),
    }
    api = A + "/documents"
    doc = client.post(api, json=body, headers=admin).json()["id"]
    key = f"{ATLAS}/{doc}"
    Filesystem(tmp_path).put(key, data)
    url = api + "/" + doc + "/finalize"
    assert client.post(url, headers=admin).status_code == 422
    with fresh_database.begin() as conn:
        conn.execute(sa.text("UPDATE ledgerflow.documents SET expires_at=now()-interval '4 hours'"))
    assert client.post(url, headers=admin).status_code == 410
    assert client.post(api, json=body, headers=admin).status_code == 410
    assert client.get(api, headers=admin).json()[0]["state"] == "expired"

    from scripts.ledgerflow_supabase import grant_cleanup

    with fresh_database.begin() as conn:
        conn.exec_driver_sql("CREATE ROLE lf_cleanup NOLOGIN NOINHERIT")
    try:
        with fresh_database.begin() as conn:
            grant_cleanup(conn)
            assert not conn.scalar(
                sa.text(
                    "SELECT has_table_privilege('lf_cleanup','ledgerflow.invoice_reviews','SELECT')"
                )
            )
        worker = fresh_database.execution_options()

        @sa.event.listens_for(worker, "begin")
        def as_maintenance(conn: sa.Connection) -> None:
            conn.exec_driver_sql("SET LOCAL ROLE lf_cleanup")

        assert cleanup(worker, Filesystem(tmp_path)) == 1
    finally:
        with fresh_database.begin() as conn:
            conn.exec_driver_sql("DROP OWNED BY lf_cleanup")
            conn.exec_driver_sql("DROP ROLE lf_cleanup")
    assert "document.cleanup" in client.get(A + "/audit.csv", headers=admin).text
    assert not (tmp_path / key).exists()
    assert cleanup(fresh_database, Filesystem(tmp_path)) == 0


def grant_demo_roles(client: TestClient, user: UUID, roles: list[str]) -> None:
    change = {"roles": roles, "active": True, "expected_revision": 0, "reason": "LF-006 test"}
    assert client.put(f"{A}/members/{user}", json=change, headers=headers(ALICE)).status_code == 200


def test_procurement_flow(client: TestClient, runtime: sa.Engine) -> None:
    from backend.app.modules.procurement.schema_v1 import events, orders

    manager, receiver, finance, buyer = (uuid4() for _ in range(4))
    grant_demo_roles(client, buyer, ["buyer", "manager"])
    grant_demo_roles(client, manager, ["manager"])
    grant_demo_roles(client, receiver, ["receiving"])
    grant_demo_roles(client, finance, ["finance_head"])
    fixture = json.loads(
        (Path(__file__).resolve().parents[3] / "data/samples/ledgerflow/records.json").read_text()
    )
    po = fixture["order"]
    vendor = {"code": po["vendor"], "name": fixture["vendor"]["name"]}
    assert client.post(A + "/vendors", headers=headers(ALICE), json=vendor).status_code == 403
    vendor_id = client.post(A + "/vendors", headers=headers(buyer), json=vendor).json()["id"]
    line = {k: str(po[k]) for k in ("sku", "unit", "quantity", "description", "unit_price")}
    scope = {"department": po["department"], "category": po["category"]}
    body = scope | {
        "vendor_id": vendor_id,
        "number": po["id"],
        "expected_revision": 0,
        "lines": [line, line | {"sku": "TABLE"}],
    }
    path = A + "/purchase-orders"
    key = headers(buyer)
    assert (
        client.post(
            path, headers=key, json=body | {"lines": [line, line | {"quantity": "0"}]}
        ).status_code
        == 422
    )
    result = client.post(path, headers=key, json=body)
    assert result.status_code == 201, result.text
    assert client.post(path, headers=key, json=body).json() == result.json()
    assert client.post(path, headers=key, json=body | {"number": "PO-102"}).status_code == 409
    assert client.post(path, headers=headers(buyer), json=body).status_code == 409
    old = result.json()["id"]
    result = client.post(path, headers=headers(buyer), json=body | {"expected_revision": 1})
    order = result.json()["id"]
    approval = path + "/" + order + "/approve"
    assert (
        client.post(
            path + "/" + old + "/approve", headers=headers(manager), json={"expected_revision": 1}
        ).status_code
        == 409
    )
    rev = {"expected_revision": 2}
    assert (
        client.post(approval, headers=headers(manager), json={"expected_revision": 1}).status_code
        == 409
    )
    for user in [buyer, ALICE, AUDITOR]:
        assert client.post(approval, headers=headers(user), json=rev).status_code == 403
    receive = A + "/receipts"
    grn = rev | {
        "order_id": order,
        "line_id": result.json()["line_ids"][0],
        "kind": "accept",
        "number": "GRN-98",
        "quantity": "8",
        "received_on": "2027-01-05",
    }
    assert client.post(receive, headers=headers(receiver), json=grn).status_code == 409
    assert client.post(approval, headers=headers(manager), json=rev).status_code == 200
    assert client.post(path, headers=headers(buyer), json=body | rev).status_code == 409
    assert (
        client.post(receive, headers=headers(receiver), json=grn).json()["net_accepted"]
        == "8.000000"
    )
    assert client.post(receive, headers=headers(receiver), json=grn).status_code == 409
    second = grn | {"number": "GRN-99", "received_on": "2027-01-08"}
    assert client.post(receive, headers=headers(receiver), json=second).status_code == 409
    assert (
        client.post(receive, headers=headers(receiver), json=second | {"quantity": "2"}).json()[
            "net_accepted"
        ]
        == "10.000000"
    )
    ret = second | {"kind": "return", "number": "RTN-1", "quantity": "11"}
    assert client.post(receive, headers=headers(receiver), json=ret).status_code == 409
    assert (
        client.post(receive, headers=headers(receiver), json=ret | {"quantity": "1"}).json()[
            "net_accepted"
        ]
        == "9.000000"
    )
    allocation = scope | {
        "amount": fixture["budget"]["allocated"],
        "period": "2027-01",
        "reference": "FIN-1",
    }
    budget = A + "/budgets/entries"
    assert client.post(budget, headers=headers(buyer), json=allocation).status_code == 403
    assert (
        client.post(
            budget, headers=headers(finance), json=allocation | {"amount": "1.001"}
        ).status_code
        == 422
    )
    assert client.post(budget, headers=headers(finance), json=allocation).status_code == 201
    assert client.post(budget, headers=headers(finance), json=allocation).status_code == 409
    data = client.get(A + "/procurement", headers=headers(AUDITOR)).json()
    exported = client.get(A + "/audit.csv", headers=headers(AUDITOR))
    assert "orders.approve" in exported.text and "budgets.allocate" in exported.text
    assert "Office Supplies" not in exported.text
    assert data["allocations"][0]["amount"] == "100000.00"
    assert len(data["receipts"]) == 3
    assert data["orders"][0]["lines"][0]["net_accepted"] == "9.000000"
    assert data["orders"][0]["lines"][1]["net_accepted"] is None
    assert data["orders"][0]["approval"]["actor"] == str(manager)
    assert data["orders"][1]["status"] == "superseded"
    assert client.get(A + "/procurement", headers=headers(BOB)).status_code == 404
    assert client.get(B + "/procurement", headers=headers(BOB)).json()["orders"] == []
    with Session(runtime) as db:
        assert not db.scalar(sa.select(orders))
        bind_context(db, BIRCH, BOB)
        assert not db.scalar(sa.select(orders))
        bind_context(db, ATLAS, AUDITOR)
        assert len(db.execute(sa.select(events)).all()) == 8
    with pytest.raises(sa.exc.DBAPIError, match="nonempty procurement"):
        command.downgrade(Config("alembic.ini"), "0004_documents")


def test_procurement_tenant_keys_and_revocation(client: TestClient) -> None:
    buyer = uuid4()
    grant_demo_roles(client, buyer, ["buyer"])
    change = {"roles": ["buyer"], "active": True, "expected_revision": 0, "reason": "Demo buyer"}
    assert client.put(f"{B}/members/{buyer}", headers=headers(BOB), json=change).status_code == 200
    key = headers(buyer)
    body = {"code": "V-07", "name": "Office Supplies"}
    first = client.post(A + "/vendors", headers=key, json=body).json()
    other = client.post(B + "/vendors", headers=key, json=body).json()
    assert first["id"] != other["id"]
    order = {
        "number": "PO-101",
        "expected_revision": 0,
        "department": "Operations",
        "category": "Furniture",
        "vendor_id": first["id"],
        "lines": [
            {
                "sku": "CHAIR-1",
                "description": "Chair",
                "unit": "each",
                "quantity": "1",
                "unit_price": "123456789012.9999",
            }
        ],
    }
    assert (
        client.post(B + "/purchase-orders", headers=headers(buyer), json=order).status_code == 404
    )
    for path, vendor in [(A, first), (B, other)]:
        assert (
            client.post(
                path + "/purchase-orders",
                headers=headers(buyer),
                json=order | {"vendor_id": vendor["id"]},
            ).status_code
            == 201
        )
        data = client.get(path + "/procurement", headers=key).json()
        assert len(data["orders"]) == 1
        assert data["orders"][0]["vendor_id"] == vendor["id"]
        assert data["orders"][0]["lines"][0]["unit_price"] == "123456789012.9999"
    assert (
        client.put(
            f"{A}/members/{buyer}",
            headers=headers(ALICE),
            json=change | {"active": False, "expected_revision": 1},
        ).status_code
        == 200
    )
    assert client.post(A + "/vendors", headers=key, json=body).status_code == 404
    assert client.get(B + "/procurement", headers=key).status_code == 200


def test_csv_import(client: TestClient) -> None:
    buyer = headers(BOTH)
    preview = A + "/imports/preview"
    body = {
        "kind": "vendors",
        "source": 'Supplier,ID\n"Office, Ltd",V-07',
        "mapping": {"code": "ID", "name": "Supplier"},
    }
    assert client.post(preview, headers=headers(AUDITOR), json=body).status_code == 403
    data = client.post(preview, headers=buyer, json=body).json()
    assert data["rows"] == [{"code": "V-07", "name": "Office, Ltd"}]
    commit = A + "/imports/" + data["batch_id"] + "/commit"
    assert client.get(A + "/procurement", headers=buyer).json()["vendors"] == []
    assert (
        client.post(
            commit, headers=buyer, json=body | {"source": "Supplier,ID\nNew,V-08"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            commit, headers=buyer, json=body | {"mapping": {"name": "ID", "code": "Supplier"}}
        ).status_code
        == 409
    )
    for _ in range(2):
        assert client.post(commit, headers=buyer, json=body).json()["imported"]
    assert client.post(preview, headers=buyer, json=body).json()["imported"]
    fields = (
        "number,vendor_code,department,category,sku,description,unit,quantity,unit_price,currency"
    )
    row = "PO-101,V-07,Ops,Furniture,S1,Chair,each,2,145.5001,INR"
    order = {
        "kind": "orders",
        "source": "\n".join([fields, row, row.replace("S1", "S2")]),
        "mapping": {k: k for k in fields.split(",")},
    }
    for bad in [
        row,
        row.replace("V-07", "V-08"),
        row.replace("Ops", "Other"),
        row.replace(",2,", ",0,"),
    ]:
        error = client.post(
            preview, headers=buyer, json=order | {"source": "\n".join([fields, row, bad])}
        ).json()
        assert error["errors"][0].startswith("Row 3") and not error["batch_id"]
    data = client.post(preview, headers=buyer, json=order).json()
    assert data["count"] == 1
    path = "/imports/" + data["batch_id"] + "/commit"
    other = uuid4()
    grant_demo_roles(client, other, ["buyer"])
    assert client.post(A + path, headers=headers(other), json=order).status_code == 409
    assert client.post(B + path, headers=buyer, json=order).status_code == 403
    for _ in range(2):
        assert client.post(A + path, headers=buyer, json=order).json()["imported"]
    records = client.get(A + "/procurement", headers=buyer).json()
    assert len(records["vendors"]) == len(records["orders"]) == 1
    po = records["orders"][0]
    assert po["status"] == "submitted" and po["revision"] == 1
    assert len(po["lines"]) == 2 and po["lines"][0]["unit_price"] == "145.5001"
    audit = client.get(A + "/audit.csv", headers=headers(AUDITOR)).text
    assert (
        audit.count("CSVImport") == 2 and data["batch_id"] in audit and "Office, Ltd" not in audit
    )


def test_stale_csv(client: TestClient) -> None:
    body = {
        "kind": "vendors",
        "source": "code,name\nA,First\nB,Second",
        "mapping": {"code": "code", "name": "name"},
    }
    buyer = headers(BOTH)
    batch = client.post(A + "/imports/preview", headers=buyer, json=body).json()["batch_id"]
    assert (
        client.post(A + "/vendors", headers=buyer, json={"code": "B", "name": "New"}).status_code
        == 201
    )
    assert client.post(f"{A}/imports/{batch}/commit", headers=buyer, json=body).status_code == 409
    assert len(client.get(A + "/procurement", headers=buyer).json()["vendors"]) == 1


def test_import_workspace_and_revocation(client: TestClient) -> None:
    user = uuid4()
    grant_demo_roles(client, user, ["buyer"])
    change = {
        "roles": ["buyer"],
        "active": True,
        "expected_revision": 0,
        "reason": "Import exercise",
    }
    assert client.put(f"{B}/members/{user}", headers=headers(BOB), json=change).status_code == 200
    buyer = headers(user)
    body = {
        "kind": "vendors",
        "source": "code,name\nA,First",
        "mapping": {"code": "code", "name": "name"},
    }
    batch = client.post(A + "/imports/preview", headers=buyer, json=body).json()["batch_id"]
    path = f"/imports/{batch}/commit"
    assert client.post(B + path, headers=buyer, json=body).status_code == 409
    assert (
        client.put(
            f"{A}/members/{user}",
            headers=headers(ALICE),
            json=change | {"active": False, "expected_revision": 1},
        ).status_code
        == 200
    )
    assert client.post(A + path, headers=buyer, json=body).status_code == 404
    for org, admin in [(A, ALICE), (B, BOB)]:
        assert client.get(org + "/procurement", headers=headers(admin)).json()["vendors"] == []


def chair_csv(kind: str, row: dict[str, str]) -> dict[str, Any]:
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(row))
    writer.writeheader()
    writer.writerow(row)
    return {"kind": kind, "source": stream.getvalue(), "mapping": {k: k for k in row}}


def test_imported_chair_workspaces(client: TestClient) -> None:
    """Seed identical purchase records, with the second delivery only in Birch."""
    seed = json.loads(
        (Path(__file__).resolve().parents[3] / "data/samples/ledgerflow/records.json").read_text(
            encoding="utf-8"
        )
    )
    po, vendor, budget = seed["order"], seed["vendor"], seed["budget"]
    vendor_csv = chair_csv("vendors", {"code": vendor["id"], "name": vendor["name"]})
    order_csv = chair_csv(
        "orders",
        {
            "number": po["id"],
            "vendor_code": po["vendor"],
            **{
                k: str(po[k])
                for k in (
                    "department",
                    "category",
                    "currency",
                    "sku",
                    "description",
                    "unit",
                    "quantity",
                    "unit_price",
                )
            },
        },
    )
    buyer, manager, receiver, finance = (uuid4() for _ in range(4))

    def post(url: str, actor: UUID, body: dict[str, Any]) -> dict[str, Any]:
        response = client.post(url, headers=headers(actor), json=body)
        assert response.is_success, response.text
        return response.json()

    def snapshot(org: str) -> dict[str, Any]:
        return client.get(org + "/procurement", headers=headers(buyer)).json()

    def import_once(org: str, body: dict[str, Any]) -> str:
        preview = post(org + "/imports/preview", buyer, body)
        assert preview["count"] == 1 and not preview["imported"], preview["errors"]
        batch = preview["batch_id"]
        assert post(f"{org}/imports/{batch}/commit", buyer, body)["imported"]
        return batch

    batches = {}
    lines = {}
    for org, admin in [(A, ALICE), (B, BOB)]:
        for user, role in [
            (buyer, "buyer"),
            (manager, "manager"),
            (receiver, "receiving"),
            (finance, "finance_head"),
        ]:
            change = {
                "roles": [role],
                "active": True,
                "expected_revision": 0,
                "reason": "Chair seed",
            }
            assert client.put(
                f"{org}/members/{user}", headers=headers(admin), json=change
            ).is_success
        import_once(org, vendor_csv)
        batches[org] = import_once(org, order_csv)
        data = snapshot(org)
        [supplier] = data["vendors"]
        [order] = data["orders"]
        [line] = order["lines"]
        assert order["vendor_id"] == supplier["id"] and supplier["code"] == po["vendor"]
        assert order["number"] == "PO-101" and order["status"] == "submitted"
        assert line["sku"] == po["sku"] == "CHAIR-1" and line["description"] == po["description"]
        assert line["quantity"] == "10.000000" and line["unit_price"] == "5000.0000"
        lines[org] = {
            "order_id": order["id"],
            "line_id": line["id"],
            "expected_revision": po["revision"],
        }
        post(
            f"{org}/purchase-orders/{order['id']}/approve",
            manager,
            {"expected_revision": po["revision"]},
        )
        allocation = {
            k: budget[k] for k in ("reference", "period", "currency", "department", "category")
        }
        post(org + "/budgets/entries", finance, allocation | {"amount": budget["allocated"]})

    assert batches[A] != batches[B]
    assert lines[A]["order_id"] != lines[B]["order_id"]
    assert lines[A]["line_id"] != lines[B]["line_id"]
    for org, other in [(A, B), (B, A)]:
        for receipt in seed["receipts"]:
            if org == A and receipt["id"] == "GRN-99":
                continue
            assert receipt["order"] == po["id"] and receipt["line"] == po["line"]
            movement = {
                "number": receipt["id"],
                "received_on": receipt["date"],
                "quantity": str(receipt["accepted"]),
                "kind": "accept",
            }
            for target in (lines[other], lines[org] | {"line_id": lines[other]["line_id"]}):
                assert (
                    client.post(
                        org + "/receipts", headers=headers(receiver), json=movement | target
                    ).status_code
                    == 404
                )
            post(org + "/receipts", receiver, movement | lines[org])

    for org, other, accepted in [(A, B, "8.000000"), (B, A, "10.000000")]:
        # The same file and actor now have a valid preview in both workspaces.
        wrong = f"{org}/imports/{batches[other]}/commit"
        assert client.post(wrong, headers=headers(buyer), json=order_csv).status_code == 409
        before = snapshot(org)
        for body in (vendor_csv, order_csv):
            replay = post(org + "/imports/preview", buyer, body)
            assert replay["imported"]
            assert post(f"{org}/imports/{replay['batch_id']}/commit", buyer, body)["imported"]
        assert snapshot(org) == before
        [order] = before["orders"]
        [line] = order["lines"]
        [allocation] = before["allocations"]
        assert len(before["vendors"]) == 1 and order["status"] == "approved"
        assert line["net_accepted"] == accepted
        assert all(
            r["order_id"] == order["id"] and r["line_id"] == line["id"] for r in before["receipts"]
        )
        assert (
            allocation["amount"] == budget["allocated"] and allocation["period"] == budget["period"]
        )
        for key in ("department", "category", "currency"):
            assert allocation[key] == order[key] == budget[key]


def test_policy_lifecycle(client: TestClient, runtime: sa.Engine) -> None:
    author, finance = uuid4(), uuid4()
    grant_demo_roles(client, author, ["finance_head", "accountant"])
    grant_demo_roles(client, finance, ["finance_head"])
    path = A + "/policies"
    rule = {
        "title": "Chair price escalation",
        "metric": "price_increase_pct",
        "operator": ">",
        "threshold": "2.00",
        "route": "manager",
        "priority": 10,
        "effective_from": "2027-01-01",
        "source": "atlas-policy.txt",
        "section": "4.2",
        "excerpt": "Unit price increases above 2% require manager review.",
    }
    reason = {"reason": "Compared against section 4.2"}
    draft = {"rule": rule, **reason}
    query = {"metric": rule["metric"], "invoice_date": "2027-01-31"}
    assert client.post(path, headers=headers(ALICE), json=draft).status_code == 403
    assert client.post(path, headers=headers(AUDITOR), json=draft).status_code == 403
    assert client.get(path, headers=headers(BOTH)).status_code == 403
    key = headers(author)
    first = client.post(path, headers=key, json=draft)
    assert first.status_code == 201, first.text
    policy = first.json()
    assert policy["source_hash"] == hashlib.sha256(rule["excerpt"].encode()).hexdigest()
    assert client.post(path, headers=key, json=draft).json() == policy
    assert client.post(path, headers=key, json=draft | {"reason": "Changed"}).status_code == 409
    url = path + "/" + policy["id"]
    assert client.post(url + "/publish", headers=headers(finance), json=reason).status_code == 409
    assert client.post(url + "/review", headers=headers(author), json=reason).status_code == 403
    assert (
        client.post(url + "/review", headers=headers(finance), json=reason).json()["status"]
        == "reviewed"
    )
    assert client.post(path + "/resolve", headers=headers(AUDITOR), json=query).status_code == 404
    assert client.post(url + "/publish", headers=headers(author), json=reason).status_code == 403
    competing = client.post(path, headers=headers(author), json=draft).json()
    race = path + "/" + competing["id"]
    assert client.post(race + "/review", headers=headers(finance), json=reason).status_code == 200
    publish_key = headers(finance)
    for _ in range(2):
        result = client.post(url + "/publish", headers=publish_key, json=reason).json()
        assert result["status"] == "published" and len(result["history"]) == 3
    assert client.post(race + "/publish", headers=headers(finance), json=reason).status_code == 409
    assert (
        client.post(race + "/withdraw", headers=headers(author), json=reason).json()["status"]
        == "withdrawn"
    )
    assert client.post(url + "/withdraw", headers=headers(author), json=reason).status_code == 409
    assert client.post(path, headers=headers(author), json=draft).status_code == 409
    replacement = draft | {
        "rule": rule
        | {"effective_from": "2027-02-01", "threshold": "3", "excerpt": "Review above 3%."},
        "replaces": policy["id"],
    }
    second = client.post(path, headers=headers(author), json=replacement).json()
    assert second["version"] == 2
    for action in ("review", "publish"):
        assert (
            client.post(
                path + "/" + second["id"] + "/" + action, headers=headers(finance), json=reason
            ).status_code
            == 200
        )
    original = client.post(path + "/resolve", headers=headers(AUDITOR), json=query).json()
    assert original["rule"] == policy["rule"] and original["status"] == "superseded"
    assert original["valid_until"] == "2027-01-31"
    assert (
        client.post(
            path + "/resolve", headers=headers(author), json=query | {"invoice_date": "2027-02-01"}
        ).json()["id"]
        == second["id"]
    )
    for user in (AUDITOR, ALICE):
        audit = client.get(A + "/audit.csv", headers=headers(user)).text
        assert audit.count("policy.publish") == 2 and rule["excerpt"] not in audit
    with Session(runtime) as db:
        from backend.app.modules.policies.schema_v1 import versions

        assert not db.scalar(sa.select(versions))
        bind_context(db, ATLAS, finance)
        with pytest.raises(sa.exc.DBAPIError):
            db.execute(versions.delete())


def test_policy_tenants(client: TestClient) -> None:
    writer, finance = uuid4(), uuid4()
    for person, role in ((writer, "accountant"), (finance, "finance_head")):
        grant_demo_roles(client, person, [role])
        change = {
            "roles": [role],
            "active": True,
            "expected_revision": 0,
            "reason": "Policy checks",
        }
        assert client.put(f"{B}/members/{person}", headers=headers(BOB), json=change).is_success
    reason = {"reason": "Check source"}
    key = headers(writer)
    for org, pct in ((A, "2"), (B, "5")):
        rule = {
            "title": "Price escalation",
            "metric": "price_increase_pct",
            "operator": ">",
            "threshold": pct,
            "route": "manager",
            "priority": 1,
            "effective_from": "2027-01-01",
            "source": "Purchases",
            "section": "4.2",
            "excerpt": f"Review above {pct}%.",
        }
        path = org + "/policies"
        ident = client.post(path, headers=key, json={"rule": rule, **reason}).json()["id"]
        other = B if org == A else A
        assert (
            client.post(
                f"{other}/policies/{ident}/review", headers=headers(finance), json=reason
            ).status_code
            == 404
        )
        for action in ("review", "publish"):
            assert client.post(
                f"{path}/{ident}/{action}", headers=headers(finance), json=reason
            ).is_success
    for org, pct in ((A, "2"), (B, "5")):
        [record] = client.get(org + "/policies", headers=key).json()
        assert record["rule"]["threshold"] == pct
    revoke = {
        "roles": ["accountant"],
        "active": False,
        "expected_revision": 1,
        "reason": "Permission revoked",
    }
    assert client.put(f"{A}/members/{writer}", headers=headers(ALICE), json=revoke).is_success
    assert client.get(A + "/policies", headers=key).status_code == 404
    assert client.get(B + "/policies", headers=key).status_code == 200


@pytest.mark.parametrize("runtime", [2], indirect=True)
def test_review_from_pdf(client: TestClient, tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    writer, manager, finance, receiver = (uuid4() for _ in range(4))
    for person, roles in [
        (writer, ["accountant", "manager"]),
        (manager, ["manager"]),
        (finance, ["finance_head"]),
        (receiver, ["receiving"]),
    ]:
        grant_demo_roles(client, person, roles)

    def post(actor: UUID, path: str, body: dict[str, Any]) -> dict[str, Any]:
        result = client.post(A + path, headers=headers(actor), json=body)
        assert result.is_success, result.text
        return result.json()

    reason = {"reason": "Verified source evidence"}
    vendor = post(BOTH, "/vendors", {"code": "V-07", "name": "Office Supplies"})
    scope = {"department": "Operations", "category": "Furniture"}
    po = post(
        BOTH,
        "/purchase-orders",
        scope
        | {
            "vendor_id": vendor["id"],
            "number": "PO-101",
            "expected_revision": 0,
            "lines": [
                {
                    "sku": "CHAIR-1",
                    "description": "Office chair",
                    "quantity": "10",
                    "unit_price": "5000",
                    "unit": "each",
                }
            ],
        },
    )
    post(manager, "/purchase-orders/" + po["id"] + "/approve", {"expected_revision": 1})
    movement = {
        "order_id": po["id"],
        "expected_revision": 1,
        "line_id": po["line_ids"][0],
        "received_on": "2027-01-05",
        "kind": "accept",
        "number": "GRN-98",
        "quantity": "8",
    }
    post(receiver, "/receipts", movement)
    post(
        finance,
        "/budgets/entries",
        scope | {"amount": "100000", "period": "2027-01", "reference": "FIN-01"},
    )
    entry = {"order_id": po["id"], "period": "2027-01", **reason}
    post(
        finance, "/shadow-entries", entry | {"reference": "S1", "kind": "spend", "amount": "40000"}
    )

    def publish(threshold: str, start: str, previous: str | None = None) -> str:
        rule = {
            "title": "Price review",
            "metric": "price_increase_pct",
            "operator": ">",
            "threshold": threshold,
            "route": "manager",
            "priority": 10,
            "effective_from": start,
            "source": "Policy",
            "section": "4.2",
            "excerpt": f"Review above {threshold}%.",
        }
        ident = post(writer, "/policies", reason | {"rule": rule, "replaces": previous})["id"]
        for action in ("review", "publish"):
            post(finance, f"/policies/{ident}/{action}", reason)
        return ident

    first = publish("2", "2027-01-01")
    data = (
        Path(__file__).resolve().parents[3] / "data/samples/ledgerflow/atlas-INV-49.pdf"
    ).read_bytes()

    def upload(name: str) -> str:
        doc = post(
            writer,
            "/documents",
            {
                "name": name,
                "size": len(data),
                "mime": "application/pdf",
                "digest": hashlib.sha256(data).hexdigest(),
            },
        )["id"]
        Filesystem(tmp_path).put(f"{ATLAS}/{doc}", data)
        post(writer, f"/documents/{doc}/finalize", {})
        return doc

    doc = upload("invoice.pdf")
    path = f"/invoices/{doc}"
    detail = client.get(A + path, headers=headers(writer)).json()
    assert detail["extraction"]["fields"]["po_number"]["value"] == "PO-101"
    assert client.get(A + path + "/page", headers=headers(writer)).content.startswith(b"\x89PNG")
    assert client.get(B + path, headers=headers(BOB)).status_code == 403
    assert client.get(A + path, headers=headers(manager)).status_code == 404
    claim = {
        "number": "INV-49",
        "po_number": "PO-101",
        "invoice_date": "2027-01-15",
        "vendor_code": "V-07",
        "currency": "INR",
        "tax_basis": "excluded",
        "charges": "0",
        "discount": "0",
        "rounding": "0",
        "confirmed": True,
        "lines": [
            {
                "sku": "CHAIR-1",
                "description": "Office chair",
                "unit": "each",
                "quantity": "10",
                "unit_price": "5200",
                "amount": "52000",
            }
        ],
        "total": "52000",
    }

    def correct(ident: str, bill: dict[str, Any]) -> dict[str, Any]:
        res = client.patch(
            A + f"/invoices/{ident}/extraction",
            headers=headers(writer),
            json=reason | {"claim": bill, "expected_revision": 0},
        )
        assert res.is_success, res.text
        return res.json()

    held = correct(doc, claim)
    assert held["status"] == "held" and held["result"]["lines"][0]["gap"] == "12000.00"

    def reconcile(rev: int, submit: bool = False) -> dict[str, Any]:
        return post(
            writer, path + "/reconcile", reason | {"expected_revision": rev, "submit": submit}
        )

    post(receiver, "/receipts", movement | {"quantity": "2", "number": "GRN-99"})
    matched = reconcile(1)
    assert matched["result"]["route"] == "MANAGER_REVIEW"
    duplicate = upload("copy.pdf")
    assert correct(duplicate, claim)["status"] == "matched"
    assert matched["result"]["evidence"]["free"] == "60000.00"
    assert reconcile(2, True)["status"] == "pending_approval"
    clash = post(writer, f"/invoices/{duplicate}/reconcile", reason | {"expected_revision": 1})
    assert "INVOICE_DUPLICATE" in clash["result"]["codes"]
    decision = f"/approvals/{doc}/decisions"
    body = reason | {"decision": "approve", "expected_revision": 3}
    assert client.post(A + decision, headers=headers(writer), json=body).status_code == 403
    assert client.get(A + path + "/page", headers=headers(manager)).status_code == 200
    publish("5", "2027-01-15", first)
    assert client.post(A + decision, headers=headers(manager), json=body).status_code == 409
    revised = client.get(A + path, headers=headers(writer)).json()
    assert revised["revision"] == 4 and revised["result"]["route"] == "ORDINARY_REVIEW"
    reconcile(4, True)
    post(receiver, "/receipts", movement | {"number": "RTN-1", "quantity": "2", "kind": "return"})
    assert (
        client.post(
            A + decision, headers=headers(manager), json=body | {"expected_revision": 5}
        ).status_code
        == 409
    )
    assert client.get(A + path, headers=headers(writer)).json()["status"] == "held"
    post(receiver, "/receipts", movement | {"number": "GRN-100", "quantity": "2"})
    reconcile(6)
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        page = pdf[0]
        rect = page.search_for("INV-49")[0]
        page.add_redact_annot(rect, text="INV-50", fontsize=10)
        page.apply_redactions()
        data = pdf.tobytes()

    other = upload("second.pdf")
    assert correct(other, claim | {"number": "INV-50"})["status"] == "matched"

    def submit(args: tuple[str, int]) -> int:
        target, revision = args
        return client.post(
            A + target + "/reconcile",
            headers=headers(writer),
            json=reason | {"expected_revision": revision, "submit": True},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(submit, [(path, 7), ("/invoices/" + other, 1)]))
    assert sorted(codes) == [200, 409]
    target, rev = (doc, 8) if codes[0] == 200 else (other, 2)
    decision = f"/approvals/{target}/decisions"
    key = headers(manager)
    for _ in range(2):
        result = client.post(A + decision, headers=key, json=body | {"expected_revision": rev})
        assert result.json()["status"] == "approved", result.text
    audit = client.get(A + f"/invoices/{target}/audit", headers=headers(AUDITOR)).json()
    assert sum(event["action"] == "approve" for event in audit) == 1
    assert (
        post(finance, decision, body | {"expected_revision": rev + 1, "decision": "reverse"})[
            "status"
        ]
        == "reversed"
    )
    assert "invoice.reverse" in client.get(A + "/audit.csv", headers=headers(ALICE)).text
    # A reversed approval restores availability. Pending funds are credited to this PO once.
    post(finance, "/shadow-entries", entry | {"reference": "S2", "kind": "spend", "amount": "7000"})
    post(
        finance, "/shadow-entries", entry | {"reference": "R", "kind": "reserve", "amount": "50000"}
    )
    remaining = other if target == doc else doc
    url = f"/invoices/{remaining}"

    def revisit(submit: bool = False) -> dict[str, Any]:
        rev = client.get(A + url, headers=headers(writer)).json()["revision"]
        return post(
            writer, url + "/reconcile", reason | {"expected_revision": rev, "submit": submit}
        )

    reserved = revisit()["result"]
    assert reserved["evidence"]["free"] == "3000.00" and reserved["uncovered"] == "2000.00"
    pending = revisit(True)
    assert (
        post(
            manager,
            f"/approvals/{remaining}/decisions",
            reason | {"decision": "return", "expected_revision": pending["revision"]},
        )["status"]
        == "returned"
    )
    assert revisit()["result"]["covered"] == "50000.00"
    post(
        finance,
        "/shadow-entries",
        entry | {"reference": "REL", "kind": "release", "amount": "50000"},
    )
    post(finance, "/shadow-entries", entry | {"reference": "S3", "kind": "spend", "amount": "7000"})
    limited = revisit()
    assert limited["status"] == "held" and limited["result"]["shortfall"] == "6000.00"
    corrected = claim | {
        "total": "50000",
        "lines": [claim["lines"][0] | {"unit_price": "5000", "amount": "50000"}],
    }
    patched = client.patch(
        A + url + "/extraction",
        headers=headers(writer),
        json=reason | {"claim": corrected, "expected_revision": limited["revision"]},
    )
    assert patched.json()["result"]["shortfall"] == "4000.00"
    post(
        finance,
        "/shadow-entries",
        entry | {"reference": "INC", "kind": "increase", "amount": "54000"},
    )

    # Commit six units on an older bill. Recheck a six-unit request against the remaining four.
    def resize(number: str, qty: int, price: int) -> dict[str, Any]:
        return claim | {
            "number": number,
            "total": str(price * qty),
            "lines": [
                claim["lines"][0]
                | {"unit_price": str(price), "quantity": str(qty), "amount": str(price * qty)}
            ],
        }

    def revise(ident: str, values: dict[str, Any]) -> dict[str, Any]:
        url = A + "/invoices/" + ident
        revision = client.get(url, headers=headers(writer)).json()["revision"]
        updated = client.patch(
            url + "/extraction",
            headers=headers(writer),
            json=reason | {"expected_revision": revision, "claim": values},
        )
        assert updated.is_success, updated.text
        return updated.json()

    assert revise(remaining, resize("INV-49", 10, 5100))["result"]["route"] == "ORDINARY_REVIEW"
    assert revise(remaining, claim | {"po_number": None})["result"]["codes"] == ["PO_MISSING"]
    assert revise(remaining, claim | {"confirmed": False})["result"]["codes"] == [
        "EXTRACTION_UNVERIFIED"
    ]
    earlier = revise(duplicate, resize("INV-47", 6, 5000))
    req = post(
        writer,
        f"/invoices/{duplicate}/reconcile",
        reason | {"expected_revision": earlier["revision"], "submit": True},
    )
    post(
        manager, f"/approvals/{duplicate}/decisions", body | {"expected_revision": req["revision"]}
    )
    smaller = revise(remaining, resize("INV-48", 6, 5000))
    if remaining == doc:
        assert "INVOICE_DUPLICATE" in smaller["result"]["codes"]
        smaller = correct(upload("third.pdf"), resize("INV-48", 6, 5000))
    assert smaller["result"]["lines"][0]["excess"] == "2.000000"
