from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import Header
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from backend.app.modules.identity.authorization import failure

from .schema_v1 import approvals, lines, orders, receipts, vendors

Code = Annotated[
    str,
    StringConstraints(
        to_upper=True, min_length=1, max_length=60, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]*$"
    ),
]
Label = Annotated[str, StringConstraints(min_length=1, max_length=120)]
Quantity = Annotated[str, Field(pattern=r"^([1-9][0-9]{0,11}|0)(\.[0-9]{1,6})?$")]
Key = Annotated[UUID, Header(alias="Idempotency-Key")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Vendor(Input):
    code: Code
    name: Label


class Line(Input):
    sku: Code
    description: Label
    unit: Code
    quantity: Quantity
    unit_price: str = Field(pattern=r"^([1-9][0-9]{0,11}|0)(\.[0-9]{1,4})?$")


class Scope(Input):
    department: Label
    category: Label
    currency: Literal["INR"] = "INR"


class Order(Scope):
    vendor_id: UUID
    number: Code
    expected_revision: int = Field(ge=0, strict=True)
    lines: list[Line] = Field(min_length=1, max_length=100)


class Approval(Input):
    expected_revision: int = Field(ge=1, strict=True)


class Receipt(Approval):
    order_id: UUID
    number: Code
    line_id: UUID
    received_on: date
    kind: Literal["accept", "return"]
    quantity: Quantity


class Allocation(Scope):
    reference: Code
    period: str = Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")
    amount: str = Field(pattern=r"^([1-9][0-9]{0,13}|0)(\.[0-9]{1,2})?$")


def conflict(message: str) -> None:
    raise failure(409, "CONFLICT", message)


def require_positive(value: str) -> Decimal:
    if Decimal(value) <= 0:
        raise failure(422, "INVALID_AMOUNT", "Enter a positive value")
    return Decimal(value)


def net_quantity() -> sa.ColumnElement:
    return sa.func.coalesce(
        sa.func.sum(
            sa.case((receipts.c.kind == "accept", receipts.c.quantity), else_=-receipts.c.quantity)
        ),
        0,
    )


class Command:
    def __init__(self, db: Session, org: UUID, actor: UUID):
        self.db = db
        self.org = org
        self.actor = actor
        self.result: dict[str, Any] = {}

    def add(self, table: sa.Table, **values: Any) -> UUID:
        ident = uuid4()
        self.db.execute(
            table.insert().values(organization_id=self.org, actor=self.actor, id=ident, **values)
        )
        return ident

    def find(self, table: sa.Table, **filters: Any) -> sa.RowMapping | None:
        return (
            self.db.execute(sa.select(table).filter_by(organization_id=self.org, **filters))
            .mappings()
            .first()
        )

    def latest(self, number: str) -> sa.RowMapping | None:
        return (
            self.db.execute(
                sa.select(orders)
                .filter_by(organization_id=self.org, number=number)
                .order_by(orders.c.revision.desc())
                .limit(1)
            )
            .mappings()
            .first()
        )

    def current(self, ident: UUID, revision: int) -> sa.RowMapping:
        order = self.find(orders, id=ident)
        if not order:
            raise failure(404, "NOT_FOUND", "Order unavailable")
        latest = self.latest(order.number)
        if not latest or latest.id != ident or revision != order.revision:
            raise failure(409, "STALE_REVISION", "Refresh and review the latest order")
        return order


def submit_order(cmd: Command, body: Order) -> dict[str, Any]:
    if not cmd.find(vendors, id=body.vendor_id):
        raise failure(404, "NOT_FOUND", "Vendor unavailable")
    prior = cmd.latest(body.number)
    if (prior.revision if prior else 0) != body.expected_revision:
        raise failure(409, "STALE_REVISION", "Order number already exists or revision changed")
    if prior and cmd.find(approvals, order_id=prior.id):
        conflict("Approved orders are locked. Use a new order number.")
    revision = body.expected_revision + 1
    ident = cmd.add(
        orders, revision=revision, **body.model_dump(exclude={"lines", "expected_revision"})
    )
    ids = []
    for pos, line in enumerate(body.lines, 1):
        line_id = cmd.add(
            lines,
            order_id=ident,
            position=pos,
            sku=line.sku,
            description=line.description,
            unit=line.unit,
            quantity=require_positive(line.quantity),
            unit_price=Decimal(line.unit_price),
        )
        ids.append(str(line_id))
    return {
        "id": str(ident),
        "revision": revision,
        "status": "submitted",
        "line_ids": ids,
    }
