"""Decimal-only comparison of confirmed claims against independent buyer evidence."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, localcontext
from decimal import Decimal as D
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator
from rapidfuzz import fuzz

from backend.app.modules.policies.domain import Reason
from backend.app.modules.procurement.commands import Code, Input, Label, Quantity

Money = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,13})(\.[0-9]{1,2})?$")]
Data = dict[str, Any]
NOTICE = "InvoiceGuard flags anomalies for human review. It does not determine fraud."


class ClaimLine(Input):
    sku: Code | None = None
    description: Label
    unit: Code
    quantity: Quantity
    unit_price: str = Field(pattern=r"^(0|[1-9][0-9]{0,11})(\.[0-9]{1,4})?$")
    amount: Money
    position: int | None = Field(None, ge=1, le=100, strict=True)
    selected: UUID | None = None


class Claim(Input):
    number: Code
    po_number: Code | None = None
    invoice_date: date
    vendor_code: Code
    currency: Code
    lines: list[ClaimLine] = Field(min_length=1, max_length=100)
    total: Money
    tax_basis: Literal["excluded", "itemized", "unknown"]
    cgst: Money | None = None
    sgst: Money | None = None
    igst: Money | None = None
    charges: Money
    discount: Money
    rounding: str = Field(pattern=r"^-?[0-9](\.[0-9]{1,2})?$")
    confirmed: bool = Field(strict=True)

    @model_validator(mode="after")
    def valid_amount(self) -> Self:
        if D(self.total) <= 0 or any(D(row.quantity) <= 0 for row in self.lines):
            raise ValueError("Positive quantities and totals required")
        return self


class Action(Reason):
    expected_revision: int = Field(ge=0, strict=True)


class Correction(Action):
    claim: Claim


class Reconcile(Action):
    submit: bool = False


class Decision(Action):
    decision: Literal["approve", "return", "reject", "cancel", "reverse"]


class Entry(Reason):
    reference: Code
    order_id: UUID
    kind: Literal["spend", "reserve", "release", "increase", "decrease"]
    period: str = Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")
    amount: Money


def money(n: D) -> str:
    return format(n.quantize(D("0.01"), rounding=ROUND_HALF_UP), "f")


def candidates(row: ClaimLine, lines: list[Data]) -> list[Data]:
    def norm(value: str) -> str:
        return " ".join(re.findall(r"\w+", value.casefold().replace("_", " ")))

    if row.sku or row.position:
        return [
            line
            for line in lines
            if (not row.sku or row.sku == line["sku"])
            and (not row.position or row.position == line["position"])
        ]
    ranked = sorted(
        (
            (fuzz.token_set_ratio(norm(row.description), norm(line["description"])), i)
            for i, line in enumerate(lines)
        ),
        reverse=True,
    )
    return [lines[i] for score, i in ranked if score >= 70]


def compare(bill: Claim, context: Data) -> Data:
    with localcontext() as ctx:
        ctx.prec = 48
        return _evaluate(bill, context)


def _evaluate(bill: Claim, c: Data) -> Data:
    result: Data = {
        "notice": NOTICE,
        "pipeline": "local-v1",
        "route": "AWAITING_DATA",
        "codes": [],
        "lines": [],
        "role": None,
        "evidence": c,
    }
    codes = result["codes"]

    def flag(code: str) -> None:
        if code not in codes:
            codes.append(code)

    if not bill.confirmed:
        flag("EXTRACTION_UNVERIFIED")
        return result
    if not c.get("order"):
        flag("PO_MISSING")
        return result
    if not c.get("approved"):
        flag("PO_UNAPPROVED")
    if c["vendor"] != bill.vendor_code:
        flag("VENDOR_MISMATCH")
    if bill.currency != "INR":
        flag("CURRENCY_MISMATCH")
    if c.get("duplicate"):
        flag("INVOICE_DUPLICATE")
    price = c.get("price")
    if not price or c.get("conflict"):
        flag("POLICY_UNRESOLVED")
    if codes:
        return result
    tax = [bill.cgst, bill.sgst, bill.igst]
    if bill.tax_basis == "unknown" or (bill.tax_basis == "itemized" and None in tax):
        flag("TAX_UNRESOLVED")
        return result
    cgst, sgst, igst = (D(t or "0") for t in tax)
    if (
        (igst and (cgst or sgst))
        or cgst != sgst
        or (bill.tax_basis == "excluded" and any((cgst, sgst, igst)))
    ):
        flag("TAX_COMPONENT_CONFLICT")
    total = D(bill.total)
    expected = (
        sum(D(row.amount) for row in bill.lines)
        + cgst
        + sgst
        + igst
        + D(bill.charges)
        - D(bill.discount)
        + D(bill.rounding)
    )
    result["expected_total"] = money(expected)
    if total != expected:
        flag("TOTAL_MISMATCH")
    for name in ("charges", "discount", "rounding"):
        if D(getattr(bill, name)):
            flag(name.upper() + "_REVIEW")
    used: dict[str, D] = {}
    role = "manager"
    escalation = False

    def trigger(rule: Data, n: D, base: D = D(1)) -> bool:
        threshold = D(rule["threshold"]) * base
        return n > threshold or (n == threshold and rule["operator"] == ">=")

    unresolved = False
    for row in bill.lines:
        choices = candidates(row, c["lines"])
        out: Data = {"candidates": [candidate["id"] for candidate in choices]}
        result["lines"].append(out)
        if row.selected:
            pool = choices if row.sku or row.position else c["lines"]
            choices = [candidate for candidate in pool if candidate["id"] == str(row.selected)]
        if len(choices) != 1:
            flag("LINE_AMBIGUOUS" if choices else "LINE_UNMATCHED")
            unresolved = True
            continue
        line = choices[0]
        ident = line["id"]
        out["line_id"] = ident
        if row.unit.casefold() != line["unit"].casefold():
            flag("UNIT_UNRESOLVED")
            unresolved = True
            continue
        if line["accepted"] is None:
            flag("RECEIPT_MISSING")
            unresolved = True
            continue
        rate = D(line["unit_price"])
        if not rate:
            flag("ZERO_ORDER_RATE")
            unresolved = True
            continue
        qty = D(row.quantity)
        actual = D(row.unit_price)
        if D(row.amount) != D(money(qty * actual)):
            flag("LINE_TOTAL_MISMATCH")
        remaining = (
            min(D(line["quantity"]), D(line["accepted"]))
            - D(line["allocated"])
            - used.get(ident, D(0))
        )
        used[ident] = used.get(ident, D(0)) + qty
        excess = max(D(0), qty - max(remaining, D(0)))
        if remaining < 0:
            flag("NEGATIVE_AVAILABILITY")
        if excess:
            flag("QUANTITY_EXCESS")
        delta = (actual - rate) * 100
        hit = trigger(price, delta, rate)
        if hit:
            flag("PRICE_ABOVE_TOLERANCE")
            escalation = True
            if price["route"] == "finance_head":
                role = "finance_head"
        out.update(
            remaining=str(remaining),
            excess=str(excess),
            quantity=str(qty),
            increase_pct=money(delta / rate),
            price_triggered=hit,
            quantity_gap=money(excess * rate),
            price_gap=money(qty * (actual - rate)),
            gap=money(qty * actual - (qty - excess) * rate),
        )
    amount = c.get("amount")
    if amount and trigger(amount, total):
        escalation = True
        flag("AMOUNT_THRESHOLD")
        if amount["route"] == "finance_head":
            role = "finance_head"
    if c.get("free") is None:
        flag("BUDGET_MISSING")
        unresolved = True
    else:
        covered = min(max(D(0), D(c["reserved"])), total)
        uncovered = total - covered
        shortfall = max(D(0), uncovered - D(c["free"]))
        result.update(
            covered=money(covered), uncovered=money(uncovered), shortfall=money(shortfall)
        )
        if shortfall:
            flag("BUDGET_SHORTFALL")
    if unresolved:
        return result
    if set(codes) - {"PRICE_ABOVE_TOLERANCE", "AMOUNT_THRESHOLD"}:
        result["route"] = "HOLD"
    else:
        result["role"] = role
        result["route"] = (
            ("FINANCE_REVIEW" if role == "finance_head" else "MANAGER_REVIEW")
            if escalation
            else "ORDINARY_REVIEW"
        )
    return result
