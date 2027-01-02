import hashlib
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import httpx
import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from backend.app.modules.identity.authorization import authorize, failure

from .audit import record
from .models import Document
from .storage import LIMIT, Storage, Unavailable

TYPES = {"application/pdf": (".pdf",), "image/png": (".png",), "image/jpeg": (".jpg", ".jpeg")}


class Reservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=5, max_length=120, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9 ._()-]+$")
    mime: Literal["application/pdf", "image/png", "image/jpeg"]
    size: int = Field(strict=True, ge=1, le=LIMIT)
    digest: str = Field(pattern="^[0-9a-f]{64}$")


def describe(doc: Document) -> dict[str, Any]:
    state = (
        "queued" if doc.job_id else "expired" if doc.expires_at <= datetime.now(UTC) else "pending"
    )
    return {
        "id": doc.id,
        "name": doc.name,
        "size": doc.size,
        "expires_at": doc.expires_at,
        "state": state,
        "job_id": doc.job_id,
    }


@contextmanager
def provider(store: Storage | None) -> Iterator[Storage]:
    if store is None:
        raise failure(503, "DISABLED", "Start the API with private storage configured")
    try:
        yield store
    except FileNotFoundError:
        raise failure(409, "MISSING", "Upload incomplete. Retry the transfer.") from None
    except httpx.HTTPStatusError as exc:
        error = failure(503, "STORAGE", "Storage unavailable. Retry later.")
        delay = exc.response.headers.get("retry-after")
        if delay and len(delay) <= 64 and delay.isascii() and delay.isprintable():
            error.headers = {"Retry-After": delay}
        raise error from None
    except (OSError, httpx.HTTPError, Unavailable, ValueError):
        raise failure(503, "STORAGE", "Storage unavailable. Retry later.") from None


def verify(data: bytes, mime: str) -> None:
    try:
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("validate.py")), mime],
            input=data,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            env={
                k: os.environ[k] for k in ("SystemRoot", "WINDIR", "TEMP", "TMP") if k in os.environ
            },
        )
    except subprocess.TimeoutExpired:
        raise failure(422, "TIMEOUT", "File too complex. Try a simpler copy.") from None
    if result.returncode:
        raise failure(
            422,
            "INVALID_FILE",
            "Use a valid, unlocked PDF up to 10 pages or a single PNG/JPEG up to 16 MP.",
        )


def document_router(
    engine: sa.Engine, authenticate: Callable[..., UUID], store: Storage | None
) -> APIRouter:
    router = APIRouter()
    Actor = Annotated[UUID, Depends(authenticate)]

    @router.get("/documents")
    def documents(org_id: UUID, actor: Actor) -> list[dict[str, Any]]:
        with Session(engine) as db, db.begin():
            authorize(db, org_id, actor, "documents.read")
            query = (
                sa.select(Document)
                .where(
                    Document.organization_id == org_id,
                    (Document.creator == actor) | Document.job_id.is_not(None),
                )
                .order_by(Document.created_at.desc())
                .limit(50)
            )
            return [describe(row) for row in db.scalars(query)]

    @router.post("/documents", status_code=201)
    def reserve(
        org_id: UUID,
        actor: Actor,
        body: Reservation,
        response: Response,
        key: Annotated[UUID, Header(alias="Idempotency-Key")],
    ) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        with Session(engine, expire_on_commit=False) as db, db.begin():
            db.execute(
                sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:org,0))"),
                {"org": str(org_id)},
            )
            authorize(db, org_id, actor, "documents.upload")
            if not body.name.lower().endswith(TYPES[body.mime]):
                raise failure(422, "FORMAT", "File extension does not match its type")
            if store is None:
                raise failure(503, "DISABLED", "Start the API with private storage configured")
            doc = db.scalar(
                sa.select(Document).filter_by(
                    organization_id=org_id, creator=actor, request_key=key
                )
            )
            if doc:
                if any(getattr(doc, k) != v for k, v in body.model_dump().items()):
                    raise failure(409, "KEY_REUSED", "Choose a new request key")
                if doc.job_id:
                    return describe(doc)
                if doc.expires_at <= datetime.now(UTC):
                    raise failure(410, "EXPIRED", "Start a new upload")
            else:
                count = db.scalar(
                    sa.select(sa.func.count())
                    .select_from(Document)
                    .filter_by(organization_id=org_id, cleaned=False)
                )
                if count >= 20:
                    raise failure(429, "QUOTA", "Workspace demo quota reached")
                doc = Document(
                    organization_id=org_id,
                    id=uuid4(),
                    creator=actor,
                    request_key=key,
                    expires_at=datetime.now(UTC) + timedelta(minutes=15),
                    **body.model_dump(),
                )
                db.add(doc)
                db.flush()
                record(db, org_id, doc.id, actor, "reserved")
        with provider(store) as storage:
            return describe(doc) | {"upload_url": storage.grant(doc.object_key)}

    def lookup(org_id: UUID, actor: UUID, document_id: UUID, write: bool) -> Document:
        with Session(engine, expire_on_commit=False) as db, db.begin():
            authorize(db, org_id, actor, "documents.upload" if write else "documents.read")
            doc = db.get(Document, (org_id, document_id))
            if not doc or (write and doc.creator != actor) or (not write and not doc.job_id):
                raise failure(404, "NOT_FOUND", "Document unavailable")
            if not doc.job_id and doc.expires_at <= datetime.now(UTC):
                raise failure(410, "EXPIRED", "Start a new upload")
            return doc

    def read(doc: Document) -> bytes:
        with provider(store) as storage:
            data = storage.read(doc.object_key)
        if len(data) != doc.size or hashlib.sha256(data).hexdigest() != doc.digest:
            raise failure(409, "MISMATCH", "Stored file differs from the reservation")
        return data

    @router.post("/documents/{document_id}/finalize", status_code=202)
    def finalize(org_id: UUID, actor: Actor, document_id: UUID) -> dict[str, Any]:
        doc = lookup(org_id, actor, document_id, True)
        if doc.job_id:
            return describe(doc)
        verify(read(doc), doc.mime)
        with Session(engine) as db, db.begin():
            db.execute(
                sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:org,0))"),
                {"org": str(org_id)},
            )
            authorize(db, org_id, actor, "documents.upload")
            row = db.get(Document, (org_id, document_id))
            if not row or row.creator != actor:
                raise failure(404, "NOT_FOUND", "Document unavailable")
            if not row.job_id:
                if row.expires_at <= datetime.now(UTC):
                    raise failure(410, "EXPIRED", "Start a new upload")
                row.job_id = uuid4()
                db.flush()
                record(db, org_id, row.id, actor, "verified")
            return describe(row)

    @router.get("/documents/{document_id}/download")
    def download(org_id: UUID, actor: Actor, document_id: UUID) -> Response:
        doc = lookup(org_id, actor, document_id, False)
        data = read(doc)
        with Session(engine) as db, db.begin():
            authorize(db, org_id, actor, "documents.read")
            record(db, org_id, document_id, actor, "download_authorized")
        return Response(
            data,
            media_type=doc.mime,
            headers={
                "Content-Disposition": f'attachment; filename="{doc.name}"',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    return router
