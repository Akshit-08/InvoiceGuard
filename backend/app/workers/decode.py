"""Decode verified document bytes without storage or application credentials."""

import io
from typing import Any

from PIL import Image, ImageOps


def pixels(page: Any) -> Image.Image:
    import pymupdf

    scale = min(2, 1600 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def ocr(image: Image.Image) -> list[list[Any]]:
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


def decode(data: bytes, mime: str, target: int) -> bytes | list[list[list[Any]]]:
    if not 0 < len(data) <= 10_000_000 or not -1 <= target <= 9:
        raise ValueError()
    pages = []
    if mime == "application/pdf":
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
        fmt = {"image/jpeg": "JPEG", "image/png": "PNG"}[mime]
        with Image.open(io.BytesIO(data), formats=[fmt]) as source:
            if (
                target > 0
                or source.width * source.height > 16_000_000
                or getattr(source, "n_frames", 1) != 1
            ):
                raise ValueError()
            image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1800, 1800))
        if target < 0:
            pages.append(ocr(image))
    if target >= 0:
        stream = io.BytesIO()
        image.save(stream, "PNG")
        return stream.getvalue()
    return pages
