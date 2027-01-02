from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Annotated, Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from backend.app.modules.documents.audit import record
from backend.app.modules.documents.models import Document
from backend.app.modules.identity.authorization import authorize, failure
from backend.app.modules.jobs.results_v1 import results
from backend.app.modules.procurement.commands import Command, Key

from .domain import NOTICE, Action, Correction, Data, Decision, Entry, Reconcile
from .repository import latest, rows
from .schema_v1 import ledger, reviews
from .service import change, describe, record_entry


def review_router(
    engine: sa.Engine,
    authenticate: Callable[..., UUID],
) -> APIRouter:
    router = APIRouter()
    Actor = Annotated[UUID, Depends(authenticate)]

    @contextmanager
    def scope(
        org: UUID, actor: UUID, write: bool = False, permission: str | None = None
    ) -> Iterator[tuple[Command, list[str]]]:
        with Session(engine, expire_on_commit=False) as db, db.begin():
            if write:
                db.execute(
                    sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:org,0))"),
                    {"org": str(org)},
                )
            else:
                db.execute(sa.text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            roles = authorize(db, org, actor, permission)
            if not set(roles) & {"accountant", "auditor", "manager", "finance_head"}:
                raise failure(403, "FORBIDDEN", "Invoice review access required.")
            yield Command(db, org, actor), roles

    def document(cmd: Command, roles: list[str], ident: UUID) -> Document:
        doc = cmd.db.get(Document, (cmd.org, ident))
        if (
            not doc
            or not doc.job_id
            or (
                not set(roles) & {"accountant", "auditor"}
                and not cmd.find(reviews, document_id=ident, action="submit")
            )
        ):
            raise failure(404, "NOT_FOUND", "Verified invoice unavailable.")
        return doc

    def saved_evidence(org: UUID, actor: UUID, ident: UUID, page: int | None = None) -> Any:
        with scope(org, actor) as (cmd, roles):
            doc = document(cmd, roles, ident)
            # PostgreSQL arrays are one-based. Fetch only the requested preview.
            column = results.c.extraction if page is None else results.c.previews[page + 1]
            row = cmd.db.execute(
                sa.select(column).where(
                    results.c.organization_id == org,
                    results.c.job_id == doc.job_id,
                    results.c.document_id == ident,
                )
            ).first()
            if row is None:
                raise failure(
                    409,
                    "RESULT_UNAVAILABLE",
                    "Saved evidence is unavailable. Check processing status before review.",
                )
            if row[0] is None:
                raise failure(404, "NOT_FOUND", "Page unavailable")
            record(cmd.db, org, ident, actor, "download_authorized")
            if page is not None:
                return bytes(row[0])
            return {key: value for key, value in row[0].items() if key != "version"}

    @router.get("/invoices")
    def inbox(org_id: UUID, actor: Actor) -> list[Data]:
        with scope(org_id, actor) as (cmd, roles):
            current = latest(cmd)
            submitted = {r.document_id for r in rows(cmd, reviews, action="submit")}
            docs = cmd.db.scalars(
                sa.select(Document)
                .where(Document.organization_id == org_id, Document.job_id.is_not(None))
                .order_by(Document.created_at.desc())
            )
            return [
                {
                    "id": str(d.id),
                    "name": d.name,
                    "status": current[d.id].status if d.id in current else "verified",
                    "updated": current[d.id].created_at if d.id in current else d.created_at,
                    "expires_at": current[d.id].snapshot.get("expires_at")
                    if d.id in current
                    else None,
                }
                for d in docs
                if set(roles) & {"accountant", "auditor"} or d.id in submitted
            ]

    @router.get("/invoices/{invoice_id}")
    def detail(org_id: UUID, invoice_id: UUID, actor: Actor) -> Data:
        with scope(org_id, actor) as (cmd, roles):
            doc = document(cmd, roles, invoice_id)
            current = latest(cmd).get(doc.id)
            if current:
                return describe(current)
        proposal = saved_evidence(org_id, actor, invoice_id)
        with scope(org_id, actor) as (cmd, roles):
            document(cmd, roles, invoice_id)
        return {
            "revision": 0,
            "status": "awaiting_data",
            "extraction": proposal,
            "notice": NOTICE,
            "digest": doc.digest,
        }

    @router.get("/invoices/{invoice_id}/page", response_class=Response)
    def page(
        org_id: UUID, invoice_id: UUID, actor: Actor, page: Annotated[int, Query(ge=0, le=9)] = 0
    ) -> Response:
        image = saved_evidence(org_id, actor, invoice_id, page)
        return Response(
            image, media_type="image/png", headers={"X-Content-Type-Options": "nosniff"}
        )

    @router.get("/invoices/{invoice_id}/runs")
    @router.get("/invoices/{invoice_id}/audit")
    def history(org_id: UUID, invoice_id: UUID, actor: Actor) -> list[Data]:
        with scope(org_id, actor) as (cmd, roles):
            document(cmd, roles, invoice_id)
            return [
                describe(r)
                for r in sorted(
                    rows(cmd, reviews, document_id=invoice_id),
                    key=lambda r: r.revision,
                    reverse=True,
                )
            ]

    def mutate(org: UUID, ident: UUID, actor: UUID, key: UUID, body: Action) -> Data:
        permission = "invoices.reconcile"
        if isinstance(body, Decision) and body.decision != "cancel":
            permission = "approvals.escalated" if body.decision == "reverse" else None
        proposal = None
        if isinstance(body, Correction) and body.expected_revision == 0:
            with scope(org, actor, permission="invoices.correct") as (cmd, roles):
                document(cmd, roles, ident)
                replay = cmd.find(reviews, actor=actor, request_key=key)
            if not replay:
                proposal = saved_evidence(org, actor, ident)
        with scope(org, actor, True, permission) as (cmd, roles):
            result = change(cmd, document(cmd, roles, ident), key, body, roles, proposal)
        if result["action"] == "stale":
            raise failure(
                409,
                "STALE_REVISION",
                "Evidence changed or the reservation expired. A new evaluation was saved. Refresh to review it.",
            )
        return result

    @router.patch("/invoices/{invoice_id}/extraction")
    def correct(org_id: UUID, invoice_id: UUID, actor: Actor, key: Key, body: Correction) -> Data:
        return mutate(org_id, invoice_id, actor, key, body)

    @router.post("/invoices/{invoice_id}/reconcile")
    def reconcile(org_id: UUID, invoice_id: UUID, actor: Actor, key: Key, body: Reconcile) -> Data:
        return mutate(org_id, invoice_id, actor, key, body)

    @router.post("/approvals/{invoice_id}/decisions")
    def decide(org_id: UUID, invoice_id: UUID, actor: Actor, key: Key, body: Decision) -> Data:
        return mutate(org_id, invoice_id, actor, key, body)

    @router.post("/shadow-entries", status_code=201)
    def finance(org_id: UUID, actor: Actor, key: Key, body: Entry) -> Data:
        with scope(org_id, actor, True, "budgets.allocate") as (cmd, _):
            return record_entry(cmd, key, body)

    @router.get("/shadow-entries")
    def entries(org_id: UUID, actor: Actor) -> list[Data]:
        with scope(org_id, actor) as (cmd, _):
            return [dict(row) | {"amount": str(row.amount)} for row in rows(cmd, ledger)]

    return router
