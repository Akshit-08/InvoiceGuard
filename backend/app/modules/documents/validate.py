"""Short-lived decoder subprocess for synthetic demo inputs."""

import io
import sys

from PIL import Image
from pypdf import PdfReader


def valid(data: bytes, mime: str) -> bool:
    if mime == "application/pdf":
        if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
            return False
        pdf = PdfReader(io.BytesIO(data), strict=True)
        return (
            not pdf.is_encrypted
            and 1 <= len(pdf.pages) <= 10
            and all(
                0 < page.mediabox.width <= 4000
                and 0 < page.mediabox.height <= 4000
                and page.mediabox.width * page.mediabox.height <= 5_000_000
                for page in pdf.pages
            )
        )
    fmt = {"image/png": "PNG", "image/jpeg": "JPEG"}[mime]
    with Image.open(io.BytesIO(data), formats=[fmt]) as img:
        if img.width * img.height > 16_000_000 or getattr(img, "n_frames", 1) != 1:
            return False
        img.verify()
    with Image.open(io.BytesIO(data), formats=[fmt]) as img:
        img.load()
    return True


if __name__ == "__main__":
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2,) * 2)
    sys.exit(0 if valid(sys.stdin.buffer.read(10_000_001), sys.argv[1]) else 1)
