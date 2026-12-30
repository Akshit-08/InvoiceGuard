"""Check the LF-002 answer key against independent source facts, without a DB."""

import csv
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pypdf import PdfReader

from backend.app.services.reading.reader import PdfTextReader
from scripts.render_ledgerflow_samples import NOTICE, SAMPLES, render_invoice

DATA = json.loads((SAMPLES / "records.json").read_text(encoding="utf-8"))
CASES = json.loads((SAMPLES / "scenarios.json").read_text(encoding="utf-8"))
EVENTS = json.loads((SAMPLES / "transitions.json").read_text(encoding="utf-8"))
with (SAMPLES / "expected.csv").open(encoding="utf-8", newline="") as stream:
    ANSWERS = list(csv.DictReader(stream))


def test_case_matrix_and_source_links() -> None:
    assert set(DATA["organizations"]) == {"atlas", "birch"}
    pairs = [(row["case"], row["org"]) for row in ANSWERS]
    assert len(pairs) == len(set(pairs)) == 20
    assert set(pairs) == {(case, org) for case in CASES for org in DATA["organizations"]}
    po, bill = DATA["order"], DATA["invoice"]
    assert po["id"] == bill["order"] == "PO-101"
    assert po["status"] == "approved"
    assert po["vendor"] == bill["vendor"] == DATA["vendor"]["id"]
    assert po["sku"] == bill["sku"] and po["unit"] == bill["unit"]
    assert po["currency"] == bill["currency"] == DATA["budget"]["currency"] == "INR"
    assert po["quantity"] * Decimal(po["unit_price"]) == Decimal(po["total"]) == 50000
    for item in DATA["receipts"] + DATA["previous_bills"]:
        assert (item["order"], item["line"]) == (po["id"], po["line"])
        assert po["approved_on"] <= item["date"] < bill["date"]
    for prior in DATA["previous_bills"]:
        assert prior["vendor"] == po["vendor"] and prior["status"] == "posted"
        assert prior["quantity"] * Decimal(prior["unit_price"]) == Decimal(prior["total"])


@pytest.mark.parametrize("org,limit", [("atlas", 2), ("birch", 5)])
def test_published_policy_and_invoice(
    org: str, limit: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The extraction package initializes optional models on import.
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("LAYOUTLM_MODEL_ID", "")
    from backend.app.services.extraction.heuristic import HeuristicExtractor

    buyer = DATA["organizations"][org]
    policy = buyer["policy"]
    assert Decimal(policy["price_increase_pct_gt"]) == limit
    assert policy["effective_from"] <= DATA["invoice"]["date"]
    assert policy["requires_human"] and policy["requires_receipt"]
    source = (SAMPLES / policy["source"]).read_text(encoding="utf-8")
    assert buyer["name"] in source
    assert (
        f"{policy['section']} Unit price increases above {limit}% require manager review." in source
    )
    sample = SAMPLES / f"{org}-INV-49.pdf"
    regenerated = tmp_path / sample.name
    render_invoice(DATA, org, regenerated)
    text = PdfReader(sample).pages[0].extract_text()
    assert text == PdfReader(regenerated).pages[0].extract_text()
    assert buyer["name"] in text and NOTICE in text
    assert date.fromisoformat(DATA["invoice"]["date"]).strftime("%d/%m/%Y") in text
    tokens, quality = PdfTextReader().read(str(sample), [])
    assert quality == 1 and {"PO-101", "CHAIR-1", "10", "5,200.00"} <= {t.text for t in tokens}
    result = HeuristicExtractor().extract(tokens)
    assert result.invoice_number.value == "INV-49"
    assert result.invoice_date.value == DATA["invoice"]["date"]
    assert result.grand_total.value == 52000
    (line,) = result.items
    assert line.description.value == "Office chair"
    assert (line.quantity.value, line.unit_price.value, line.line_total.value) == (10, 5200, 52000)
    for field in (result.invoice_number, result.grand_total):
        assert field.page == 0 and field.bbox and all(0 <= x <= 1 for x in field.bbox)


@pytest.mark.parametrize("row", ANSWERS, ids=[f"{r['case']}-{r['org']}" for r in ANSWERS])
def test_handwritten_expectations(row: dict[str, str]) -> None:
    case = CASES[row["case"]]
    bill = DATA["invoice"] | case.get("bill", {})
    assert Decimal(bill["unit_price"]) * bill["quantity"] == Decimal(bill["total"])
    if not case.get("order_available", True) or case.get("unverified_field"):
        assert row["route"] == "AWAITING_DATA"
        assert row["codes"] == (
            "PO_MISSING" if not case.get("order_available", True) else "EXTRACTION_UNVERIFIED"
        )
        assert all(
            row[key] == ""
            for key in ("remaining_qty", "excess_qty", "free_inr", "uncovered_inr", "shortfall_inr")
        )
        return

    po = DATA["order"]
    receipts = {r["id"]: r for r in DATA["receipts"]}
    previous = {b["id"]: b for b in DATA["previous_bills"]}
    accepted = sum(receipts[k]["accepted"] - receipts[k]["returned"] for k in case["receipts"])
    used = sum(previous[k]["quantity"] for k in case["previous_bills"])
    available = min(po["quantity"], accepted) - used
    excess = max(0, bill["quantity"] - available)
    assert (int(row["remaining_qty"]), int(row["excess_qty"])) == (available, excess)

    budget = DATA["budget"]
    snapshot = budget["snapshots"][case["budget"]]
    reserved = snapshot["reservations"]
    free = (
        Decimal(budget["allocated"])
        - Decimal(snapshot["spent"])
        - sum(map(Decimal, reserved.values()))
    )
    uncovered = max(0, Decimal(bill["total"]) - Decimal(reserved.get(po["id"], "0")))
    shortfall = max(0, uncovered - free)
    assert (
        Decimal(row["free_inr"]),
        Decimal(row["uncovered_inr"]),
        Decimal(row["shortfall_inr"]),
    ) == (free, uncovered, shortfall)

    policy = DATA["organizations"][row["org"]]["policy"]
    ceiling = Decimal(po["unit_price"]) * (1 + Decimal(policy["price_increase_pct_gt"]) / 100)
    flags = {
        "QUANTITY_EXCESS": excess > 0,
        "PRICE_ABOVE_TOLERANCE": Decimal(bill["unit_price"]) > ceiling,
        "BUDGET_SHORTFALL": shortfall > 0,
    }
    assert list(filter(None, row["codes"].split("|"))) == [
        k for k, active in flags.items() if active
    ]
    if excess or shortfall:
        assert row["route"] == "HOLD"
    else:
        assert row["route"] == (
            policy["action"] if flags["PRICE_ABOVE_TOLERANCE"] else "ORDINARY_REVIEW"
        )


def test_transition_specifications_reference_valid_inputs() -> None:
    assert {t["id"] for t in EVENTS} == {
        "policy_change",
        "receipt_reversal",
        "concurrent_approvals",
    }
    for transition in EVENTS:
        assert transition["org"] in DATA["organizations"]
        scenario = CASES[transition["case"]]
        first, second = transition["events"]
        outcome = transition["expected"]
        if first["type"] == "parallel_approval":
            assert first["invoice"] != second["invoice"]
            assert first["quantity"] == second["quantity"] == outcome["allocated_quantity"]
            assert outcome["successful_decisions"] == 1
        else:
            assert second["type"] == "approve_original_run"
            assert outcome["preserve_original_run"] and outcome["code"] == "STALE_REVISION"
            if first["type"] == "reverse_receipt":
                assert set(scenario["receipts"]) - {first["receipt"]} == set(
                    CASES[outcome["reevaluate_as"]]["receipts"]
                )
            else:
                assert first["type"] == "supersede_policy"
                assert first["effective_from"] <= DATA["invoice"]["date"]
