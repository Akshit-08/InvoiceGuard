"""Stateless CPU operations shared by the local adapter and future job dispatcher."""

from backend.app.schemas.processing import ExtractionV1

from .decode import decode
from .extract import propose


def process(data: bytes, mime: str) -> ExtractionV1:
    pages = decode(data, mime, -1)
    if isinstance(pages, bytes):
        raise ValueError("Expected page evidence")
    return ExtractionV1(version="extraction.v1", **propose(pages))


def preview(data: bytes, mime: str, page: int) -> bytes:
    image = decode(data, mime, page)
    if not isinstance(image, bytes):
        raise ValueError("Expected rendered page")
    return image
