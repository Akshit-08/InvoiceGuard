"""Render the two fictional LF-002 supplier invoices without accessing the application DB."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

SAMPLES = Path(__file__).resolve().parents[1] / "data" / "samples" / "ledgerflow"
NOTICE = "InvoiceGuard flags anomalies for human review. It does not determine fraud."


def render_invoice(records: dict[str, Any], org: str, target: Path) -> None:
    bill = records["invoice"]
    buyer = records["organizations"][org]["name"]
    vendor = records["vendor"]
    pdf = Canvas(str(target), pagesize=A4, invariant=1)
    pdf.setTitle(f"{bill['id']} | {buyer} | Fictional invoice")
    pdf.setAuthor(vendor["name"])
    ink, muted, accent = "#142F38", "#485F68", "#006A61"

    def text(
        x: int,
        y: int,
        value: str,
        size: int = 11,
        color: str = ink,
        bold: bool = False,
        right: bool = False,
    ) -> None:
        pdf.setFillColor(HexColor(color))
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        (pdf.drawRightString if right else pdf.drawString)(x, y, value)

    def line(y: int) -> None:
        pdf.setStrokeColor(HexColor("#C6D6D8"))
        pdf.line(42, y, 553, y)

    text(42, 783, vendor["name"], 19, accent, True)
    text(553, 785, "FICTIONAL SAMPLE   /   DO NOT PAY", 9, muted, True, True)
    line(757)
    text(42, 694, "Invoice", 36, ink, True)
    text(553, 705, f"Invoice No: {bill['id']}", 14, ink, True, True)
    issue = date.fromisoformat(bill["date"])
    text(553, 680, f"Invoice Date: {issue:%d/%m/%Y}", 11, muted, right=True)
    text(42, 608, "BILL TO", 9, muted, True)
    text(42, 584, buyer, 15, ink, True)
    text(340, 608, "PURCHASE ORDER", 9, muted, True)
    text(340, 584, bill["order"], 15, ink, True)
    pdf.setFillColor(HexColor(ink))
    pdf.rect(42, 502, 511, 33, stroke=0, fill=1)
    for x, name in [
        (54, "Description"),
        (283, "Qty"),
        (404, "Unit price (INR)"),
        (540, "Amount (INR)"),
    ]:
        text(x, 515, name, 10, "#FFFFFF", True, x != 54)
    text(54, 471, bill["description"], 12, ink, True)
    text(54, 450, bill["sku"], 10, muted)
    text(283, 471, str(bill["quantity"]), 12, right=True)
    text(404, 471, f"{Decimal(bill['unit_price']):,.2f}", 12, right=True)
    total = f"{Decimal(bill['total']):,.2f}"
    text(540, 471, total, 12, right=True)
    line(428)
    text(540, 379, f"Grand Total: {bill['currency']} {total}", 19, accent, True, True)
    text(42, 288, "Training document", 12, ink, True)
    text(
        42,
        265,
        "All parties and transactions are fictional. This example excludes taxes and shipping.",
        10,
        muted,
    )
    text(42, 247, "For testing only. No payment is due.", 10, muted)
    line(88)
    text(42, 62, NOTICE, 9, muted)
    text(553, 62, "1 / 1", 9, muted, right=True)
    pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    source = json.loads((SAMPLES / "records.json").read_text(encoding="utf-8"))
    for key in ("atlas", "birch"):
        render_invoice(source, key, SAMPLES / f"{key}-INV-49.pdf")
