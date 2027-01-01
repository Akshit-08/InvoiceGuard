"""Read a consistent workspace snapshot for reconciliation and shadow accounting."""

from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal as D
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException

from backend.app.modules.documents.models import Document
from backend.app.modules.identity.authorization import failure
from backend.app.modules.policies.domain import Selection, select_policy
from backend.app.modules.policies.routes import load
from backend.app.modules.procurement.commands import Command
from backend.app.modules.procurement.schema_v1 import (
    approvals,
    budgets,
    lines,
    orders,
    receipts,
    vendors,
)

from .domain import Claim, Data, compare, money
from .schema_v1 import ledger, reviews


def rows(cmd: Command, table: sa.Table, **filters: Any) -> list[sa.RowMapping]:
    return list(
        cmd.db.execute(
            sa.select(table)
            .filter_by(organization_id=cmd.org, **filters)
            .order_by(table.c.created_at, table.c.id)
        ).mappings()
    )


def latest(cmd: Command) -> dict[UUID, sa.RowMapping]:
    query = (
        sa.select(reviews)
        .filter_by(organization_id=cmd.org)
        .distinct(reviews.c.document_id)
        .order_by(reviews.c.document_id, reviews.c.revision.desc())
    )
    return {row.document_id: row for row in cmd.db.execute(query).mappings()}


def active_event(row: sa.RowMapping) -> bool:
    return row.status == "approved" or (
        row.status == "pending_approval"
        and datetime.fromisoformat(row.snapshot["expires_at"]) > datetime.now(UTC)
    )


def budget(cmd: Command, order: sa.RowMapping, period: str, active: list[sa.RowMapping]) -> Data:
    scope = {"department": order.department, "category": order.category, "period": period}
    allocations = rows(cmd, budgets, **scope)
    total = sum((a.amount for a in allocations), D(0))
    free = total
    reserved = D(0)
    sources = [
        {"id": str(a.id), "reference": a.reference, "kind": "allocation", "amount": money(a.amount)}
        for a in allocations
    ]
    scoped = {o.id for o in rows(cmd, orders, department=order.department, category=order.category)}
    for entry in rows(cmd, ledger, period=period):
        if entry.order_id not in scoped:
            continue
        sources.append(
            {
                "id": str(entry.id),
                "reference": entry.reference,
                "kind": entry.kind,
                "amount": money(entry.amount),
            }
        )
        free += entry.amount if entry.kind in ("increase", "release") else -entry.amount
        if entry.order_id == order.id and entry.kind in ("reserve", "release"):
            reserved += entry.amount if entry.kind == "reserve" else -entry.amount
    spent = pending = D(0)
    for event in active:
        run = event.snapshot["result"]
        evidence = run["evidence"]
        if evidence["scope"] != scope:
            continue
        if event.status == "approved":
            spent += D(event.snapshot["claim"]["total"])
        else:
            pending += D(event.snapshot["claim"]["total"])
        free -= D(run["uncovered"])
        if evidence["order_id"] == str(order.id):
            reserved -= D(run["covered"])
    return {
        "scope": scope,
        "sources": sources,
        "allocation": money(total),
        "free": money(free) if allocations else None,
        "reserved": money(reserved),
        "posted": money(spent),
        "pending": money(pending),
    }


def evaluate(cmd: Command, doc: UUID, bill: Claim) -> Data:
    order = cmd.latest(bill.po_number) if bill.po_number else None
    if not order or not bill.confirmed:
        return compare(bill, {})
    vendor = cmd.find(vendors, id=order.vendor_id)
    approval = cmd.find(approvals, order_id=order.id)
    active = [e for ident, e in latest(cmd).items() if ident != doc and active_event(e)]
    c = budget(cmd, order, bill.invoice_date.isoformat()[:7], active)
    allocated: dict[str, D] = defaultdict(lambda: D(0))
    digest = cmd.db.get(Document, (cmd.org, doc)).digest
    for event in active:
        prior = event.snapshot["claim"]
        if digest == event.snapshot["digest"] or (
            prior["vendor_code"] == bill.vendor_code and prior["number"] == bill.number
        ):
            c["duplicate"] = True
        for item in event.snapshot["result"]["lines"]:
            allocated[item["line_id"]] += D(item["quantity"])
    c.update(
        order=order.number,
        order_id=str(order.id),
        revision=order.revision,
        vendor=vendor.code,
        vendor_name=vendor.name,
        approved=str(approval.id) if approval else None,
        lines=[],
    )
    for line in sorted(
        rows(cmd, lines, order_id=order.id), key=lambda candidate: candidate.position
    ):
        moves = rows(cmd, receipts, line_id=line.id)
        net = sum((m.quantity if m.kind == "accept" else -m.quantity for m in moves), D(0))
        c["lines"].append(
            dict(
                id=str(line.id),
                position=line.position,
                sku=line.sku,
                description=line.description,
                unit=line.unit,
                quantity=str(line.quantity),
                unit_price=str(line.unit_price),
                allocated=str(allocated[str(line.id)]),
                accepted=str(net) if moves else None,
                receipts=[
                    {
                        "id": str(m.id),
                        "number": m.number,
                        "kind": m.kind,
                        "quantity": str(m.quantity),
                        "date": m.received_on.isoformat(),
                    }
                    for m in moves
                ],
            )
        )
    policies = load(cmd.db, cmd.org)
    for key, metric in [("price", "price_increase_pct"), ("amount", "invoice_amount")]:
        try:
            selected = select_policy(
                Selection(
                    metric=metric,
                    invoice_date=bill.invoice_date,
                    department=order.department,
                    category=order.category,
                ),
                policies,
            )
        except HTTPException as error:
            if error.detail["code"] == "AMBIGUOUS_POLICY":
                c["conflict"] = True
            elif error.detail["code"] != "NO_POLICY":
                raise
        else:
            c[key] = selected.rule.model_dump(mode="json") | {
                "id": str(selected.id),
                "version": selected.version,
                "source_hash": selected.source_hash,
            }
    return compare(bill, c)


def require_order(cmd: Command, ident: UUID) -> sa.RowMapping:
    order = cmd.find(orders, id=ident)
    if not order or not cmd.find(approvals, order_id=ident):
        raise failure(404, "NOT_FOUND", "Choose an approved order in this workspace.")
    return order
