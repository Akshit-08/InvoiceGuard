import csv
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from backend.app.modules.review.domain import Claim, candidates, compare
from backend.app.modules.review.extract import extract

ROOT = Path(__file__).resolve().parents[3] / "data/samples/ledgerflow"
DATA = json.loads((ROOT / "records.json").read_text())
CASES = json.loads((ROOT / "scenarios.json").read_text())
EXPECTED = list(csv.DictReader((ROOT / "expected.csv").read_text().splitlines()))


def chair(case: str, org: str) -> tuple[Claim, dict[str, Any]]:
    scenario = CASES[case]
    bill = DATA["invoice"] | scenario.get("bill", {})
    order = DATA["order"]
    budget = DATA["budget"]
    state = budget["snapshots"][scenario["budget"]]
    reserve = sum((Decimal(x) for x in state["reservations"].values()), Decimal(0))
    accepted = sum(r["accepted"] for r in DATA["receipts"] if r["id"] in scenario["receipts"])
    allocated = sum(
        r["quantity"] for r in DATA["previous_bills"] if r["id"] in scenario["previous_bills"]
    )
    claim = Claim.model_validate(
        dict(
            number=bill["id"],
            vendor_code=bill["vendor"],
            invoice_date=bill["date"],
            currency="INR",
            po_number=bill["order"],
            confirmed="unverified_field" not in scenario,
            lines=[
                dict(
                    sku=bill["sku"],
                    description=bill["description"],
                    quantity=str(bill["quantity"]),
                    unit=bill["unit"],
                    unit_price=bill["unit_price"],
                    amount=bill["total"],
                )
            ],
            total=bill["total"],
            tax_basis="excluded",
            charges="0",
            discount="0",
            rounding="0",
        )
    )
    evidence = dict(
        order=order["id"],
        approved=True,
        vendor=order["vendor"],
        price=dict(
            operator=">",
            route="manager",
            threshold=DATA["organizations"][org]["policy"]["price_increase_pct_gt"],
        ),
        lines=[order | dict(accepted=str(accepted), allocated=str(allocated), position=1)],
        free=str(Decimal(budget["allocated"]) - Decimal(state["spent"]) - reserve),
        reserved=str(reserve),
    )
    return claim, evidence if scenario.get("order_available", True) else {}


@pytest.mark.parametrize("answer", EXPECTED, ids=[r["case"] + "-" + r["org"] for r in EXPECTED])
def test_reference(answer: dict[str, str]) -> None:
    bill, evidence = chair(answer["case"], answer["org"])
    run = compare(bill, evidence)
    assert run["route"] == answer["route"]
    assert set(run["codes"]) == set(filter(None, answer["codes"].split("|")))
    if answer["remaining_qty"]:
        item = run["lines"][0]
        assert Decimal(item["remaining"]) == Decimal(answer["remaining_qty"])
        assert Decimal(item["excess"]) == Decimal(answer["excess_qty"])
        assert Decimal(evidence["free"]) == Decimal(answer["free_inr"])
        for key in ("shortfall", "uncovered"):
            assert run[key] == answer[key + "_inr"]
        if answer["case"] == "partial":
            assert (
                item["gap"] == "12000.00"
                and item["price_gap"] == "2000.00"
                and item["quantity_gap"] == "10000.00"
            )


def test_linkage_and_tax() -> None:
    bill, evidence = chair("full", "atlas")
    line = bill.lines[0]
    line.sku = "WRONG"
    assert "LINE_UNMATCHED" in compare(bill, evidence)["codes"]
    line.sku = None
    line.description = "HP ProBook 440 G10 Notebook"
    laptop = {"description": "HP ProBook 440-G10 Laptop"}
    assert len(candidates(line, [laptop, laptop])) == 2
    line.description = "Office chair"
    evidence["lines"] *= 2
    assert "LINE_AMBIGUOUS" in compare(bill, evidence)["codes"]
    bill.tax_basis = "unknown"
    assert compare(bill, evidence)["route"] == "AWAITING_DATA"


def test_original_pdf() -> None:
    fields = extract((ROOT / "atlas-INV-49.pdf").read_bytes(), "application/pdf")["fields"]
    assert fields["po_number"]["value"] == "PO-101"
    assert fields["lines.0.sku"]["value"] == "CHAIR-1"
    assert fields["invoice_date"]["value"] == "2027-01-15"
    assert fields["total"]["value"] == "52000.00"
    assert all(f["page"] == 0 and all(0 <= v <= 1 for v in f["bbox"]) for f in fields.values())


def test_compact_ocr_total(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app.modules.review import extract as reader

    compact = [[["GrandTotal:INR52,000.00", [0.4, 0.6, 0.8, 0.7], 0.83, "ocr"]]]
    monkeypatch.setattr(reader, "decode", lambda *args: json.dumps(compact).encode())
    amount = reader.extract(b"scan", "image/png")["fields"]["total"]
    assert amount["value"] == "52000.00" and amount["conf"] == 0.83
