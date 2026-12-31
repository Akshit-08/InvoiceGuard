"""Buyer CSV imports. Only fingerprints and successful write summaries persist."""

import csv
import hashlib
import io
import json
from collections.abc import Callable
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from backend.app.modules.identity.authorization import authorize, failure

from .commands import Code, Command, Line, Order, Scope, Vendor, submit_order
from .import_schema import batches
from .schema_v1 import events, orders, vendors


class Source(BaseModel, extra="forbid"):
    kind: Literal["vendors", "orders"]
    source: str = Field(min_length=1, max_length=524288)
    mapping: dict[str, str] | None = Field(default=None, max_length=20)

    def digest(self) -> str:
        return hashlib.sha256(self.source.encode()).hexdigest()

    def fingerprint(self) -> str:
        data = json.dumps([self.kind, self.digest(), self.mapping], sort_keys=True)
        return hashlib.sha256(data.encode()).hexdigest()


class OrderRow(Scope, Line):
    vendor_code: Code
    number: Code


class Preview(BaseModel):
    headers: list[str]
    fields: list[str]
    errors: list[str] = []
    rows: list[dict[str, str]] = []
    count: int = 0
    batch_id: UUID | None = None
    imported: bool = False


def parse(body: Source) -> tuple[Preview, list[Vendor | OrderRow]]:
    if "\x00" in body.source or len(body.source.encode()) > 524288:
        raise failure(422, "INVALID_CSV", "Use a UTF-8 CSV up to 512 KiB without null characters.")
    reader = csv.reader(io.StringIO(body.source.removeprefix("\ufeff"), newline=""), strict=True)
    model = Vendor if body.kind == "vendors" else OrderRow
    fields = list(model.model_fields)
    try:
        headers = [v.strip() for v in next(reader, [])]
        if (
            not 1 <= len(headers) <= 50
            or any(not h or len(h) > 100 for h in headers)
            or len({h.casefold() for h in headers}) != len(headers)
        ):
            raise failure(
                422, "INVALID_CSV", "Use 1–50 unique, non-empty column names up to 100 characters."
            )
        result = Preview(headers=headers, fields=fields)
        mapping = body.mapping
        if mapping is None:
            return result, []
        if (
            set(mapping) != set(fields)
            or not set(mapping.values()) <= set(headers)
            or len(set(mapping.values())) != len(fields)
        ):
            raise failure(422, "INVALID_MAPPING", "Choose a different CSV column for every field.")
        rows = []
        for i, row in enumerate(reader, 2):
            if i > 501:
                raise failure(422, "INVALID_CSV", "Split the file into batches of up to 500 rows.")
            if len(row) != len(headers):
                result.errors.append(f"Row {i} — expected {len(headers)} columns, got {len(row)}.")
                continue
            values = dict(zip(headers, row, strict=True))
            try:
                item = model.model_validate({k: values[v] for k, v in mapping.items()})
            except ValidationError as exc:
                for error in exc.errors():
                    field = error["loc"][0]
                    hint = {
                        "quantity": "Use a positive number with up to 6 decimal places.",
                        "unit_price": "Use a non-negative price with up to 4 decimal places.",
                        "currency": "Only INR is supported.",
                    }.get(field, error["msg"])
                    result.errors.append(f"Row {i} — {field}: {hint}")
                continue
            rows.append(item)
            result.rows.append(item.model_dump())
        if not rows and not result.errors:
            result.errors.append("Add at least one data row.")
        return result, rows
    except csv.Error as exc:
        raise failure(
            422, "INVALID_CSV", f"Check CSV formatting near line {reader.line_num}."
        ) from exc


def validate(cmd: Command, preview: Preview, rows: list[Vendor | OrderRow]) -> list[Vendor | Order]:
    codes = {r.code if isinstance(r, Vendor) else r.vendor_code for r in rows}
    known = dict(
        cmd.db.execute(
            sa.select(vendors.c.code, vendors.c.id).where(
                vendors.c.organization_id == cmd.org, vendors.c.code.in_(codes)
            )
        ).all()
    )
    numbers = {r.number for r in rows if isinstance(r, OrderRow)}
    existing = set(
        cmd.db.scalars(
            sa.select(orders.c.number).where(
                orders.c.organization_id == cmd.org, orders.c.number.in_(numbers)
            )
        )
    )
    grouped: dict[str, Order] = {}
    new: dict[str, Vendor] = {}
    for i, row in enumerate(rows, 2):
        if isinstance(row, Vendor):
            if row.code in known or row.code in new:
                preview.errors.append(f"Row {i} — vendor {row.code} already exists or repeats.")
            new[row.code] = row
            continue
        if row.vendor_code not in known:
            preview.errors.append(f"Row {i} — add vendor {row.vendor_code} first.")
            continue
        if row.number in existing:
            preview.errors.append(f"Row {i} — {row.number} already exists. Use manual revision.")
            continue
        if Decimal(row.quantity) <= 0:
            preview.errors.append(f"Row {i} — quantity must be positive.")
            continue
        vendor_id = known[row.vendor_code]
        line = Line(**row.model_dump(include=set(Line.model_fields)))
        order = grouped.get(row.number)
        if not order:
            grouped[row.number] = Order(
                number=row.number,
                vendor_id=vendor_id,
                expected_revision=0,
                department=row.department,
                category=row.category,
                lines=[line],
            )
        elif (order.vendor_id, order.department, order.category) != (
            vendor_id,
            row.department,
            row.category,
        ):
            preview.errors.append(
                f"Row {i} — vendor, department and category must agree for {row.number}."
            )
        elif len(order.lines) >= 100:
            preview.errors.append(f"Row {i} — maximum 100 lines per order.")
        elif line in order.lines:
            preview.errors.append(f"Row {i} — duplicate line for {row.number}.")
        else:
            order.lines.append(line)
    return [*new.values(), *grouped.values()]


def import_router(engine: sa.Engine, authenticate: Callable[..., UUID]) -> APIRouter:
    router = APIRouter(prefix="/imports")
    Actor = Annotated[UUID, Depends(authenticate)]

    def process(org: UUID, actor: UUID, body: Source, batch_id: UUID | None = None) -> Preview:
        with Session(engine) as db, db.begin():
            db.execute(
                sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:org,0))"), {"org": str(org)}
            )
            authorize(db, org, actor, "orders.submit")
            cmd = Command(db, org, actor)
            preview, rows = parse(body)
            fingerprint = body.fingerprint()
            batch = cmd.find(batches, actor=actor, fingerprint=fingerprint)
            if batch_id and (not batch or batch.id != batch_id):
                raise failure(409, "PREVIEW_REQUIRED", "File or mapping changed. Preview again.")
            if body.mapping is None or preview.errors:
                return preview
            if batch:
                prior = cmd.find(events, actor=actor, request_key=batch.id)
                if prior:
                    if prior.payload.get("fingerprint") != fingerprint:
                        raise failure(409, "KEY_REUSED", "Batch key already in use.")
                    return Preview(
                        headers=preview.headers,
                        fields=preview.fields,
                        imported=True,
                        count=prior.result["count"],
                        batch_id=batch.id,
                    )
            records = validate(cmd, preview, rows)
            if preview.errors:
                if batch_id:
                    raise failure(
                        409, "STALE_PREVIEW", "Records changed. Preview again to review conflicts."
                    )
                return preview
            preview.count = len(records)
            preview.batch_id = (
                batch.id
                if batch
                else cmd.add(
                    batches, kind=body.kind, source_hash=body.digest(), fingerprint=fingerprint
                )
            )
            if batch_id:
                ids = []
                for record in records:
                    if isinstance(record, Vendor):
                        ids.append(str(cmd.add(vendors, **record.model_dump())))
                    else:
                        ids.append(submit_order(cmd, record)["id"])
                cmd.add(
                    events,
                    request_key=batch_id,
                    action="orders.submit",
                    payload={
                        "type": "CSVImport",
                        "kind": body.kind,
                        "target": str(batch_id),
                        "fingerprint": fingerprint,
                    },
                    result={"count": len(ids), "ids": ids},
                )
                preview.imported = True
            return preview

    @router.post("/preview")
    def preview(org_id: UUID, actor: Actor, body: Source) -> Preview:
        return process(org_id, actor, body)

    @router.post("/{batch_id}/commit")
    def commit(org_id: UUID, actor: Actor, batch_id: UUID, body: Source) -> Preview:
        return process(org_id, actor, body, batch_id)

    return router
