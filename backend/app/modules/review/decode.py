"""Isolated input decoder. Only accepts bytes on stdin. No application credentials."""

import io
import json
import sys
from typing import Any

from PIL import Image, ImageOps


def pixels(page: Any) -> Image.Image:
    import pymupdf

    scale = min(2, 1600 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def ocr(image: Image.Image) -> list[list[Any]]:
    try:
        import numpy as np
        from rapidocr_onnxruntime import RapidOCR

        if not hasattr(ocr, "engine"):
            setattr(ocr, "engine", RapidOCR())
        rows, _ = getattr(ocr, "engine")(np.asarray(image)[:, :, ::-1].copy())
        result = []
        for box, text, confidence in rows or []:
            xs, ys = zip(*box)
            result.append(
                [
                    text,
                    [
                        min(xs) / image.width,
                        min(ys) / image.height,
                        max(xs) / image.width,
                        max(ys) / image.height,
                    ],
                    float(confidence),
                    "ocr",
                ]
            )
        return result
    except Exception:
        return []


def main() -> None:
    data = sys.stdin.buffer.read(10000001)
    target = int(sys.argv[2])
    pages = []
    if sys.argv[1] == "application/pdf":
        import pymupdf

        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if not 1 <= len(pdf) <= 10:
                raise ValueError()
            if target >= 0:
                image = pixels(pdf[target])
            else:
                for page in pdf:
                    rows = []
                    for x, y, r, b, t, *_ in page.get_text("words")[:4000]:
                        rect = pymupdf.Rect(x, y, r, b) * page.rotation_matrix
                        width, height = page.rect.width, page.rect.height
                        rows.append(
                            [
                                t[:200],
                                [
                                    rect.x0 / width,
                                    rect.y0 / height,
                                    rect.x1 / width,
                                    rect.y1 / height,
                                ],
                                1.0,
                                "pdf",
                            ]
                        )
                    pages.append(rows if len(rows) >= 4 else ocr(pixels(page)))
    else:
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        image.thumbnail((1800, 1800))
        if target < 0:
            pages.append(ocr(image))
    if target >= 0:
        image.save(sys.stdout.buffer, "PNG")
    else:
        sys.stdout.buffer.write(json.dumps(pages).encode())


if __name__ == "__main__":
    main()
