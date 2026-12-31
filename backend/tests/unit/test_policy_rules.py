from datetime import date
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from backend.app.modules.policies.domain import (
    Policy,
    Rule,
    Selection,
    check_interval,
    select_policy,
)

BASE = {
    "title": "Purchases",
    "metric": "invoice_amount",
    "operator": ">=",
    "threshold": "50000.00",
    "route": "finance_head",
    "priority": 10,
    "effective_from": "2027-01-01",
    "effective_until": "2027-01-31",
    "source": "Procedure",
    "section": "1",
    "excerpt": "Review at least INR 50000.",
}


def policy(**changes: object) -> Policy:
    rule = Rule.model_validate(BASE | changes)
    return Policy(
        id=uuid4(),
        actor=uuid4(),
        rule=rule,
        version=1,
        source_hash="demo",
        replaces=None,
        status="published",
        valid_until=rule.effective_until,
        history=[],
    )


def test_scope_before_priority() -> None:
    query = Selection(
        metric="invoice_amount",
        department="OPERATIONS",
        category="Office   chairs",
        invoice_date=date(2027, 1, 31),
    )
    items = {}
    for rule in [
        policy(priority=999),
        policy(category="Office chairs"),
        policy(department="Operations"),
        policy(department="Operations", priority=20),
        policy(department="Operations", category="Office chairs", priority=1),
    ]:
        items[rule.id] = rule
        assert select_policy(query, items) == rule
    for other in [
        policy(department="other"),
        policy(metric="price_increase_pct"),
        policy(effective_until="2027-01-30"),
    ]:
        items[other.id] = other
    assert select_policy(query, items).rule.priority == 1
    query.invoice_date = date(2027, 2, 1)
    with pytest.raises(HTTPException) as missing:
        select_policy(query, items)
    assert missing.value.detail["code"] == "NO_POLICY"


def test_conflicts_and_inclusive_dates() -> None:
    first = policy(department="Ops")
    second = policy(department="ops", effective_from="2027-01-31")
    items = {first.id: first}
    with pytest.raises(HTTPException) as overlap:
        check_interval(second.rule, None, items)
    assert overlap.value.detail["code"] == "POLICY_OVERLAP"
    assert (
        check_interval(
            policy(department="Ops", effective_from="2027-02-01", effective_until=None).rule,
            None,
            items,
        )
        == 1
    )
    items[second.id] = second
    with pytest.raises(HTTPException) as conflict:
        select_policy(
            Selection(metric="invoice_amount", department="ops", invoice_date=date(2027, 1, 31)),
            items,
        )
    assert conflict.value.detail["code"] == "AMBIGUOUS_POLICY"


@pytest.mark.parametrize(
    "change",
    [
        {"threshold": "1.001"},
        {"threshold": "-2"},
        {"threshold": 1.0},
        {"currency": "USD"},
        {"operator": "="},
        {"priority": 1000},
        {"effective_until": "2026-12-31"},
        {"route": "admin"},
        {"excerpt": " "},
        {"page": 0},
        {"date_basis": "upload_date"},
    ],
)
def test_invalid_rule(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Rule.model_validate(BASE | change)
