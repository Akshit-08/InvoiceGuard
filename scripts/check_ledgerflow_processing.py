"""Run from the repository root with synthetic data only. Requires no database."""

import sys
from pathlib import Path

from backend.app.ledgerflow import create_app
from backend.app.modules.review.processing import LocalProcessor


def main() -> None:
    pdf = Path("data/samples/ledgerflow/atlas-INV-49.pdf").read_bytes()
    processor = LocalProcessor()
    result = processor.extract(pdf, "application/pdf")
    assert result["fields"]["po_number"]["value"] == "PO-101"
    assert result["fields"]["total"]["value"] == "52000.00"
    image = processor.preview(pdf, "application/pdf", 0)
    scan = processor.extract(image, "image/png")
    assert any(f["source"] == "ocr" for f in scan["fields"].values())
    assert callable(create_app)
    for name in ("pymupdf", "rapidocr_onnxruntime", "numpy", "onnxruntime", "torch"):
        assert name not in sys.modules, f"API imported {name}"
    print("LedgerFlow native PDF, PNG preview, OCR and API import checks passed.")


if __name__ == "__main__":
    main()
