from collections.abc import Callable, Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.modules.identity.authorization import authorize, failure

from .commands import (
    Allocation,
    Approval,
    Command,
    Input,
    Key,
    Order,
    Receipt,
    Vendor,
    conflict,
    net_quantity,
    require_positive,
    submit_order,
)
from .imports import import_router
from .schema_v1 import approvals, budgets, events, lines, orders, receipts, vendors


def procurement_router(engine: sa.Engine, authenticate: Callable[..., UUID]) -> APIRouter:
    router = APIRouter()
    Actor = Annotated[UUID, Depends(authenticate)]

    @contextmanager
    def write(
        org: UUID, actor: UUID, key: UUID, permission: str, body: Input, target: UUID | None = None
    ) -> Iterator[Command]:
        payload = {
            "type": type(body).__name__,
            "target": str(target) if target else None,
            "body": body.model_dump(mode="json"),
        }
        with Session(engine) as db, db.begin():
            # Same lock as membership edits. Serializes revisions, replays and receipt totals.
            db.execute(
                sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:org,0))"), {"org": str(org)}
            )
            authorize(db, org, actor, permission)
            cmd = Command(db, org, actor)
            prior = cmd.find(events, actor=actor, request_key=key)
            if prior:
                if prior.payload != payload:
                    raise failure(409, "KEY_REUSED", "Request key already used for different data")
                cmd.result = prior.result
            yield cmd
            if not prior:
                cmd.add(
                    events, request_key=key, action=permission, payload=payload, result=cmd.result
                )

    @router.post("/vendors", status_code=201)
    def vendor(org_id: UUID, actor: Actor, key: Key, body: Vendor) -> dict[str, Any]:
        with write(org_id, actor, key, "orders.submit", body) as cmd:
            if not cmd.result:
                if cmd.find(vendors, code=body.code):
                    conflict("Vendor code already exists")
                cmd.result = {"id": str(cmd.add(vendors, **body.model_dump()))}
            return cmd.result

    @router.post("/purchase-orders", status_code=201)
    def submit(org_id: UUID, actor: Actor, key: Key, body: Order) -> dict[str, Any]:
        with write(org_id, actor, key, "orders.submit", body) as cmd:
            if cmd.result:
                return cmd.result
            cmd.result = submit_order(cmd, body)
            return cmd.result

    @router.post("/purchase-orders/{order_id}/approve")
    def approve(
        org_id: UUID, order_id: UUID, actor: Actor, key: Key, body: Approval
    ) -> dict[str, Any]:
        with write(org_id, actor, key, "orders.approve", body, order_id) as cmd:
            if cmd.result:
                return cmd.result
            order = cmd.current(order_id, body.expected_revision)
            if order.actor == actor:
                raise failure(403, "SELF_APPROVAL", "A different manager must approve this order")
            if cmd.find(approvals, order_id=order_id):
                conflict("Order already approved")
            cmd.result = {"id": str(cmd.add(approvals, order_id=order_id)), "status": "approved"}
            return cmd.result

    @router.post("/receipts", status_code=201)
    def receive(org_id: UUID, actor: Actor, key: Key, body: Receipt) -> dict[str, Any]:
        with write(org_id, actor, key, "receipts.confirm", body) as cmd:
            if cmd.result:
                return cmd.result
            cmd.current(body.order_id, body.expected_revision)
            approved = cmd.find(approvals, order_id=body.order_id)
            if not approved:
                conflict("Approve the order before receiving goods")
            line = cmd.find(lines, id=body.line_id, order_id=body.order_id)
            if not line:
                raise failure(404, "NOT_FOUND", "Order line unavailable")
            previous = cmd.find(receipts, number=body.number)
            if previous and (previous.order_id, previous.kind, previous.received_on) != (
                body.order_id,
                body.kind,
                body.received_on,
            ):
                conflict("Receipt number belongs to another delivery")
            if cmd.find(receipts, number=body.number, line_id=body.line_id):
                conflict("Receipt already posted for this line")
            current, last = cmd.db.execute(
                sa.select(net_quantity(), sa.func.max(receipts.c.received_on)).where(
                    receipts.c.organization_id == org_id, receipts.c.line_id == body.line_id
                )
            ).one()
            if last and body.received_on < last:
                conflict("Post receipts in date order")
            qty = require_positive(body.quantity)
            net = current + (qty if body.kind == "accept" else -qty)
            if net < 0 or net > line.quantity:
                conflict("Net received must be between zero and the ordered quantity")
            ident = cmd.add(
                receipts, **(body.model_dump(exclude={"expected_revision"}) | {"quantity": qty})
            )
            cmd.result = {"id": str(ident), "net_accepted": format(net, ".6f")}
            return cmd.result

    @router.post("/budgets/entries", status_code=201)
    def allocate(org_id: UUID, actor: Actor, key: Key, body: Allocation) -> dict[str, Any]:
        with write(org_id, actor, key, "budgets.allocate", body) as cmd:
            if cmd.result:
                return cmd.result
            if cmd.find(budgets, reference=body.reference):
                conflict("Allocation reference already posted")
            ident = cmd.add(
                budgets, **(body.model_dump() | {"amount": require_positive(body.amount)})
            )
            cmd.result = {"id": str(ident), "status": "allocated"}
            return cmd.result

    @router.get("/procurement")
    def overview(org_id: UUID, actor: Actor) -> dict[str, Any]:
        with Session(engine) as db, db.begin():
            db.execute(sa.text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            authorize(db, org_id, actor)

            def rows(table: sa.Table) -> list[dict[str, Any]]:
                query = (
                    sa.select(table)
                    .where(table.c.organization_id == org_id)
                    .order_by(table.c.created_at.desc(), table.c.id)
                )
                return [
                    {k: str(v) if isinstance(v, Decimal) else v for k, v in row.items()}
                    for row in db.execute(query).mappings()
                ]

            revisions = rows(orders)
            accepted = {
                key: format(value, ".6f")
                for key, value in db.execute(
                    sa.select(receipts.c.line_id, net_quantity())
                    .where(receipts.c.organization_id == org_id)
                    .group_by(receipts.c.line_id)
                )
            }
            approved = {row["order_id"]: row for row in rows(approvals)}
            by_order: dict[UUID, list[dict[str, Any]]] = {}
            for line in rows(lines):
                line["net_accepted"] = accepted.get(line["id"])
                by_order.setdefault(line["order_id"], []).append(line)
            latest: dict[str, int] = {}
            for row in revisions:
                latest[row["number"]] = max(latest.get(row["number"], 0), row["revision"])
            for row in revisions:
                row["lines"] = sorted(by_order[row["id"]], key=lambda item: item["position"])
                row["approval"] = approved.get(row["id"])
                row["status"] = (
                    "approved"
                    if row["approval"]
                    else "submitted"
                    if row["revision"] == latest[row["number"]]
                    else "superseded"
                )
            return {
                "vendors": rows(vendors),
                "orders": revisions,
                "receipts": rows(receipts),
                "allocations": rows(budgets),
            }

    router.include_router(import_router(engine, authenticate))
    return router
