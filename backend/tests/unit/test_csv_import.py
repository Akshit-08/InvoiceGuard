from pathlib import Path

import pytest
from fastapi import HTTPException

from backend.app.modules.procurement.imports import Source, parse

SAMPLES = Path(__file__).resolve().parents[3] / "data/samples/ledgerflow"


@pytest.mark.parametrize(
    "source",
    [
        "code,Code\nA,B",
        "code,\n1,2",
        "code,name\nA,\x00",
        'code,name\nA,"oops',
        "code,name\n" + "A,B\n" * 501,
    ],
)
def test_invalid_csv(source: str) -> None:
    with pytest.raises(HTTPException) as error:
        parse(Source(kind="vendors", source=source, mapping={"code": "code", "name": "name"}))
    assert error.value.detail["code"] == "INVALID_CSV"


def test_mapping_and_row_errors() -> None:
    source = "\ufeffID,Name\r\nA\r\nB,\r\n"
    with pytest.raises(HTTPException):
        parse(Source(kind="vendors", source=source, mapping={"code": "ID", "name": "ID"}))
    preview, _ = parse(
        Source(kind="vendors", source=source, mapping={"code": "ID", "name": "Name"})
    )
    assert [e[:5] for e in preview.errors] == ["Row 2", "Row 3"]


def test_csv_examples() -> None:
    vendors = Source(
        kind="vendors",
        source=(SAMPLES / "vendors.csv").read_text(),
        mapping={"code": "Supplier ID", "name": "Supplier Name"},
    )
    orders = Source(kind="orders", source=(SAMPLES / "orders.csv").read_text())
    columns, _ = parse(orders)
    orders.mapping = {k: k for k in columns.fields}
    preview, _ = parse(orders)
    assert len(preview.rows) == 2 and not preview.errors
    assert {r["vendor_code"] for r in preview.rows} == {parse(vendors)[0].rows[0]["code"]}
    orders.source = orders.source.replace("INR", "USD")
    assert len(parse(orders)[0].errors) == 2
