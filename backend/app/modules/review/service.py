"""All decisions and allocations use the same transaction lock as procurement and policy writes."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa

from backend.app.modules.documents.models import Document
from backend.app.modules.identity.authorization import failure
from backend.app.modules.procurement.commands import Command
from backend.app.schemas.contracts import Field

from .domain import NOTICE, Action, Claim, Correction, Data, Decision, Entry, Reconcile
from .repository import active_event, budget, evaluate, latest, require_order, rows
from .schema_v1 import ledger, reviews


def evidence_fields(claim: Claim, proposal: Data) -> Data:
    """Keep the original excerpt and location alongside a manual override."""
    values = claim.model_dump(mode="json")
    for i, line in enumerate(values.pop("lines")):
        values.update({f"lines.{i}.{k}": v for k, v in line.items()})
    result = {}
    for name, value in values.items():
        original = proposal["fields"].get(name, {})
        if original and value == original["value"]:
            result[name] = original
        else:
            result[name] = Field(
                value=value,
                raw=original.get("raw"),
                bbox=original.get("bbox"),
                page=original.get("page"),
                conf=1 if claim.confirmed else 0,
                source="user_edit",
            ).model_dump()
    return result


def describe(row: sa.RowMapping) -> Data:
    return {
        "id": str(row.id),
        "revision": row.revision,
        "action": row.action,
        "actor": str(row.actor),
        "created_at": row.created_at.isoformat(),
        "reason": row.reason,
        "status": row.status,
        **row.snapshot,
    }


def conflict(message: str) -> None:
    raise failure(409, "STALE_REVISION", message)


def record_entry(cmd: Command, key: UUID, entry: Entry) -> Data:
    prior = cmd.find(ledger, actor=cmd.actor, request_key=key)
    values = entry.model_dump() | {"amount": Decimal(entry.amount)}
    if prior:
        if any(prior[k] != v for k, v in values.items()):
            conflict("Request key already used.")
        return {"id": str(prior.id)}
    if cmd.find(ledger, reference=entry.reference):
        conflict("Finance reference already posted.")
    order = require_order(cmd, entry.order_id)
    state = budget(cmd, order, entry.period, [r for r in latest(cmd).values() if active_event(r)])
    amount = Decimal(entry.amount)
    if not amount or state["free"] is None:
        conflict("Provide a positive amount and an existing allocation.")
    if entry.kind == "release" and amount > Decimal(state["reserved"]):
        conflict("Release exceeds unused PO reservation.")
    if entry.kind in ("spend", "reserve", "decrease") and amount > Decimal(state["free"]):
        conflict("Insufficient free budget.")
    return {"id": str(cmd.add(ledger, request_key=key, **values))}


def change(
    cmd: Command,
    doc: Document,
    key: UUID,
    body: Action,
    roles: list[str],
    proposal: Data | None = None,
) -> Data:
    action = (
        body.decision
        if isinstance(body, Decision)
        else (
            "correct"
            if isinstance(body, Correction)
            else "submit"
            if isinstance(body, Reconcile) and body.submit
            else "reconcile"
        )
    )
    digest = hashlib.sha256(
        json.dumps([str(doc.id), action, body.model_dump(mode="json")], sort_keys=True).encode()
    ).hexdigest()
    prior = cmd.find(reviews, actor=cmd.actor, request_key=key)
    if prior:
        if prior.request_hash != digest:
            conflict("Request key already used for a different action.")
        return describe(prior)
    current = latest(cmd).get(doc.id)
    if body.expected_revision != (current.revision if current else 0):
        conflict("The invoice changed. Refresh and review the latest revision.")
    if not current and not isinstance(body, Correction):
        conflict("Confirm the invoice fields first.")
    old = current.snapshot if current else {}
    previous = current.status if current else "new"
    if previous in ("approved", "rejected", "reversed") and action != "reverse":
        conflict("This review is closed.")
    snapshot = old.copy()
    if isinstance(body, Decision):
        if action == "reverse":
            if previous != "approved" or "finance_head" not in roles:
                conflict("Only approved invoices can be reversed.")
        elif previous != "pending_approval":
            conflict("There is no pending request.")
        if action != "cancel":
            if action != "reverse" and old["result"]["role"] not in roles:
                raise failure(403, "WRONG_ROLE", "The assigned approval role is required.")
            if (
                cmd.actor == doc.creator
                or cmd.actor == current.actor
                or any(
                    r.actor == cmd.actor and r.action in ("correct", "submit", "reconcile")
                    for r in rows(cmd, reviews, document_id=doc.id)
                )
            ):
                raise failure(403, "SELF_APPROVAL", "A separate reviewer must decide this invoice.")
        status = {
            "approve": "approved",
            "reject": "rejected",
            "return": "returned",
            "cancel": "cancelled",
            "reverse": "reversed",
        }[action]
        if action == "approve":
            computed = evaluate(cmd, doc.id, Claim.model_validate(old["claim"]))
            if computed != old["result"] or not active_event(current):
                action = "stale"
                status = (
                    "held"
                    if computed["route"] == "HOLD"
                    else "awaiting_data"
                    if computed["route"] == "AWAITING_DATA"
                    else "matched"
                )
                snapshot["result"] = computed
        snapshot.pop("expires_at", None)
    else:
        if previous == "pending_approval" and active_event(current):
            conflict("Cancel or return the pending request before editing.")
        if isinstance(body, Correction):
            bill = body.claim
            if not current:
                if not proposal:
                    conflict("Source evidence unavailable.")
                snapshot.update(extraction=proposal, digest=doc.digest, notice=NOTICE)
        else:
            bill = Claim.model_validate(old["claim"])
        snapshot["fields"] = evidence_fields(bill, snapshot["extraction"])
        result = evaluate(cmd, doc.id, bill)
        snapshot.update(claim=bill.model_dump(mode="json"), result=result)
        snapshot.pop("expires_at", None)
        status = {"HOLD": "held", "AWAITING_DATA": "awaiting_data"}.get(result["route"], "matched")
        if action == "submit":
            if previous != "matched" or result != old["result"] or status != "matched":
                conflict("Evidence changed or a hold remains. Reconcile again.")
            status = "pending_approval"
            snapshot["expires_at"] = (datetime.now(UTC) + timedelta(hours=24)).isoformat()
    ident = cmd.add(
        reviews,
        document_id=doc.id,
        request_key=key,
        request_hash=digest,
        revision=body.expected_revision + 1,
        action=action,
        status=status,
        reason=body.reason,
        snapshot=snapshot,
    )
    return describe(cmd.find(reviews, id=ident))
