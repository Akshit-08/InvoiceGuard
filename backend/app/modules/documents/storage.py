"""Server-only access. Never log requests, signed URLs or provider errors."""

import re
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs, urlsplit

import httpx

LIMIT = 10_000_000
BUCKET = "ledgerflow-documents"


class Unavailable(Exception):
    pass


class Storage(Protocol):
    def grant(self, key: str) -> str | None: ...
    def read(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class Filesystem:
    """Private local fixtures. No public URL or static mount."""

    def __init__(self, root: Path):
        self.root = root

    def grant(self, key: str) -> None:
        return None

    def put(self, key: str, data: bytes) -> None:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(data)

    def read(self, key: str) -> bytes:
        with (self.root / key).open("rb") as source:
            return source.read(LIMIT + 1)

    def delete(self, key: str) -> None:
        (self.root / key).unlink(missing_ok=True)


class Supabase:
    def __init__(self, ref: str, secret: str):
        if not re.fullmatch("[a-z0-9]{20}", ref) or not secret.startswith("sb_secret_"):
            raise ValueError("Expected a project reference and server-only secret key")
        self.base = f"https://{ref}.supabase.co/storage/v1"
        self.headers = {"apikey": secret}

    def check(self) -> None:
        result = httpx.get(f"{self.base}/bucket/{BUCKET}", headers=self.headers, timeout=10)
        result.raise_for_status()
        info = result.json()
        if (
            info.get("public") is not False
            or not 0 < int(info.get("file_size_limit") or 0) <= 10 * 1024**2
            or set(info.get("allowed_mime_types") or [])
            != {"application/pdf", "image/jpeg", "image/png"}
        ):
            raise ValueError("Check bucket privacy, size limit and MIME restrictions")

    def grant(self, key: str) -> str:
        path = f"/object/upload/sign/{BUCKET}/{key}"
        result = httpx.post(self.base + path, headers=self.headers, json={}, timeout=10)
        result.raise_for_status()
        try:
            url = urlsplit(result.json()["url"])
            if url.path != path or not parse_qs(url.query).get("token"):
                raise Unavailable
            return self.base + path + "?" + url.query
        except (ValueError, KeyError, TypeError):
            raise Unavailable from None

    def read(self, key: str) -> bytes:
        with httpx.stream(
            "GET",
            f"{self.base}/object/authenticated/{BUCKET}/{key}",
            headers=self.headers,
            timeout=15,
        ) as response:
            if response.status_code == 404:
                raise FileNotFoundError
            if response.status_code == 400:
                response.read()
                if response.json().get("error") in ("not_found", "NoSuchKey", "Not Found"):
                    raise FileNotFoundError
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes(65536):
                data.extend(chunk)
                if len(data) > LIMIT:
                    break
            return bytes(data)

    def delete(self, key: str) -> None:
        result = httpx.request(
            "DELETE",
            f"{self.base}/object/{BUCKET}",
            headers=self.headers,
            json={"prefixes": [key]},
            timeout=15,
        )
        result.raise_for_status()
