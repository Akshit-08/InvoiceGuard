"""Local extraction proposals. Every populated value links back to original page evidence."""

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.app.modules.identity.authorization import failure
from backend.app.schemas.contracts import Field

Word = list[Any]


def decode(data: bytes, mime: str, page: int = -1) -> bytes:
    try:
        return subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("decode.py")), mime, str(page)],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=70,
            env={
                k: os.environ[k]
                for k in ("SystemRoot", "WINDIR", "TEMP", "TMP", "PATH")
                if k in os.environ
            },
        ).stdout
    except (subprocess.SubprocessError, OSError):
        raise failure(422, "DECODER", "Unable to read this file. Try a simpler export.") from None


def extract(data: bytes, mime: str) -> dict[str, Any]:
    try:
        pages = json.loads(decode(data, mime).splitlines()[-1])
    except (ValueError, IndexError):
        raise failure(422, "DECODER", "Could not read the source. Try another file.") from None
    fields = {}
    count = 0
    for index, words in enumerate(pages):

        def put(name: str, parts: list[Word], value: str | None = None, page: int = index) -> None:
            if not parts or name in fields:
                return
            boxes = [p[1] for p in parts]
            box = [(min if i < 2 else max)(b[i] for b in boxes) for i in range(4)]
            raw = " ".join(p[0] for p in parts)
            fields[name] = Field[str](
                value=value or raw,
                raw=raw,
                conf=min(0.95, *(p[2] for p in parts)),
                source=parts[0][3],
                page=page,
                bbox=[max(0, min(1, n)) for n in box],
            ).model_dump()

        rows: list[list[Word]] = []
        for word in sorted(words, key=lambda w: w[1][1]):
            if not rows or word[1][1] - rows[-1][0][1][1] > 0.006:
                rows.append([])
            rows[-1].append(word)
        for row in rows:
            row.sort(key=lambda w: w[1][0])
        if rows:
            put("vendor_name", rows[0])
        in_table = False
        for pos, row in enumerate(rows):
            text = " ".join(w[0] for w in row)
            if re.search(r"\b(qty|quantity)\b", text, re.I) and re.search(
                "price|rate|amount", text, re.I
            ):
                in_table = True
            for key, pattern in [
                ("number", r"invoice\s*(?:no\.?|number|#|id)\s*[:#-]?\s*([\w./-]+)"),
                (
                    "po_number",
                    r"(?:purchase order|\bP\.?O\.?)\s*(?:no\.?|number|#)?\s*[:#]?\s*([A-Z0-9][\w./-]*\d[\w./-]*)",
                ),
                ("invoice_date", r"\b(\d{2}[/.-]\d{2}[/.-]\d{4}|\d{4}-\d{2}-\d{2})\b"),
                ("currency", r"\b(INR|USD|EUR|GBP)\b"),
                ("vendor_code", r"vendor\s*(?:code|id)\s*:?\s*([\w./-]+)"),
            ]:
                match = re.search(pattern, text, re.I)
                if match:
                    raw = match[1]
                    value = raw.upper()
                    if key == "invoice_date" and len(raw.split("-")[0]) != 4:
                        try:
                            value = (
                                datetime.strptime(re.sub("[.-]", "/", raw), "%d/%m/%Y")
                                .date()
                                .isoformat()
                            )
                        except ValueError:
                            continue
                    put(key, [w for w in row if raw in w[0]] or row, value)
            if re.search("bill to", text, re.I) and pos + 1 < len(rows):
                put("buyer_name", [w for w in rows[pos + 1] if w[1][0] < 0.5])
            if re.search("purchase order", text, re.I) and pos + 1 < len(rows):
                for w in rows[pos + 1]:
                    if re.fullmatch(r"(?i)PO[-/]?\w*[0-9]\w*", w[0]):
                        put("po_number", [w])
            if re.search(r"(?i)(grand\s*total|total\s*due|amount\s*due|invoice\s*total)", text):
                in_table = False
                m = re.search(r"([0-9][0-9,]*(?:\.\d+)?)\s*$", text)
                if m:
                    put("total", row[-1:], m[1].replace(",", ""))
            if (
                in_table
                and len(row) >= 4
                and count < 100
                and all(re.fullmatch(r"[\d,]+(?:\.\d+)?", w[0]) for w in row[-3:])
            ):
                prefix = f"lines.{count}."
                for key, w in zip(("quantity", "unit_price", "amount"), row[-3:], strict=True):
                    put(prefix + key, [w], w[0].replace(",", ""))
                desc = row[:-3]
                if len(desc) > 1 and re.fullmatch(r"(?i)each|pcs|kg|box|units?", desc[-1][0]):
                    put(prefix + "unit", desc[-1:])
                    desc = desc[:-1]
                if len(desc) > 1 and re.fullmatch(r"[A-Z]+[-/]\w+", desc[0][0]):
                    put(prefix + "sku", desc[:1])
                    desc = desc[1:]
                put(prefix + "description", desc)
                if (
                    pos + 1 < len(rows)
                    and len(rows[pos + 1]) == 1
                    and re.fullmatch(r"[A-Za-z0-9]+[-/]\w+", rows[pos + 1][0][0])
                ):
                    put(prefix + "sku", rows[pos + 1])
                count += 1
    return {"pages": len(pages), "fields": fields, "line_count": max(1, count)}
