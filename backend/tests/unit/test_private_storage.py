from io import BytesIO
from unittest.mock import Mock

import httpx
import pytest
from fastapi import HTTPException
from pypdf import PdfWriter

from backend.app.modules.documents.routes import verify
from backend.app.modules.documents.storage import BUCKET, Supabase


@pytest.mark.parametrize("pages,locked", [(1, False), (11, False), (1, True)])
def test_pdf_limits(pages: int, locked: bool) -> None:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=600, height=800)
    if locked:
        writer.encrypt("fixture")
    out = BytesIO()
    writer.write(out)
    if locked or pages > 10:
        with pytest.raises(HTTPException):
            verify(out.getvalue(), "application/pdf")
    else:
        verify(out.getvalue(), "application/pdf")


def test_private_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    store = Supabase("a" * 20, "sb_secret_example")
    info = {
        "public": True,
        "file_size_limit": 10000000,
        "allowed_mime_types": ["image/png", "image/jpeg", "application/pdf"],
    }
    response = Mock()
    response.json.return_value = info
    monkeypatch.setattr(httpx, "get", Mock(return_value=response))
    with pytest.raises(ValueError):
        store.check()
    info["public"] = False
    store.check()
    path = f"/object/upload/sign/{BUCKET}/org/doc"
    response.json.return_value = {"url": path + "?token=example"}
    post = Mock(return_value=response)
    monkeypatch.setattr(httpx, "post", post)
    assert store.grant("org/doc") == store.base + path + "?token=example"
    assert post.call_args.kwargs["headers"] == {"apikey": "sb_secret_example"}
