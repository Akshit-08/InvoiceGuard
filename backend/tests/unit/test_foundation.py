from decimal import Decimal

import pytest

from backend.app.modules.documents.audit import safe
from scripts.rehearse_ledgerflow import amount


@pytest.mark.parametrize("value", ["=SUM(A1)", "  +1", "-1", "@reference", "\t=1", "\n=3"])
def test_csv_untrusted_cells(value: str) -> None:
    assert safe(value) == "'" + value


def test_shadow_money() -> None:
    assert amount(52000.5, "INR") == Decimal("52000.50")
    assert amount(0.1 + 0.2, "INR") is None
    assert amount(5.5, "USD") is None
    assert amount(None, "INR") is None
