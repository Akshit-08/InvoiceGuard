"""One configured workspace per worker. Only active leases can fetch or submit data."""

import base64
import hashlib
import io
import secrets
from typing import Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, Request, Response
from PIL import Image
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from backend.app.modules.documents.routes import provider
from backend.app.modules.documents.storage import Storage
from backend.app.modules.identity.authorization import failure
from backend.app.schemas.worker import MAX_BODY, Completed, Failed, Lease, WorkerConfig


def validated_pages(body: Completed) -> list[bytes]:
    try:
        if len(body.result.previews) != body.result.extraction.pages:
            raise ValueError
        pages = []
        for encoded in body.result.previews:
            data = base64.b64decode(encoded, validate=True)
            with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
                if max(image.size) > 1800 or image.n_frames != 1:
                    raise ValueError
                image.verify()
            pages.append(data)
        return pages
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        raise failure(422, "INVALID_RESULT", "Invalid preview data") from None


def worker_router(engine: sa.Engine, store: Storage | None, config: WorkerConfig) -> APIRouter:
    def authenticate(authorization: str = Header(default="")) -> None:
        expected = "Bearer " + config.token.get_secret_value()
        if not secrets.compare_digest(authorization.encode(), expected.encode()):
            raise failure(401, "WORKER_AUTH", "Worker authentication required")

    router = APIRouter(
        prefix="/internal/worker", dependencies=[Depends(authenticate)], include_in_schema=False
    )
    identity = {"org": config.organization_id, "worker": config.worker_id}

    @router.post("/heartbeat", status_code=204)
    def heartbeat() -> None:
        if store is None:
            raise failure(503, "DISABLED", "Document storage unavailable")
        with engine.begin() as conn:
            conn.execute(sa.text("SELECT ledgerflow.worker_heartbeat(:org,:worker)"), identity)

    @router.post("/recover", status_code=204)
    def recover() -> None:
        with engine.begin() as conn:
            conn.execute(sa.text("SELECT ledgerflow.recover_jobs(:org)"), identity)

    @router.post("/claim")
    def claim() -> Lease | None:
        if store is None:
            raise failure(503, "DISABLED", "Document storage unavailable")
        with engine.begin() as conn:
            row = conn.scalar(sa.text("SELECT ledgerflow.claim_job(:org,:worker)"), identity)
            return Lease.model_validate(row) if row else None

    def step(action: str, lease: Lease, pages: list[bytes] | None = None) -> dict[str, Any]:
        stmt = sa.text("""SELECT ledgerflow.worker_step(:org,:worker,:job_id,:attempt,
            :lease_id,:digest,:action,:reason,:proposal,:images)""").bindparams(
            sa.bindparam("proposal", type_=JSONB(none_as_null=True)),
            sa.bindparam("images", type_=ARRAY(sa.LargeBinary)),
        )
        args = (
            identity
            | lease.model_dump(include=set(Lease.model_fields))
            | {
                "action": action,
                "reason": lease.reason if isinstance(lease, Failed) else None,
                "proposal": lease.result.extraction.model_dump()
                if isinstance(lease, Completed)
                else None,
                "images": pages,
            }
        )
        with engine.begin() as conn:
            row = conn.scalar(stmt, args)
            if row is None:
                raise failure(409, "LEASE", "Inactive or outdated job attempt")
            return row

    @router.post("/source")
    def source(lease: Lease) -> Response:
        doc = step("source", lease)
        with provider(store) as storage:
            data = storage.read(f"{config.organization_id}/{doc['document_id']}")
        if len(data) != doc["size"] or hashlib.sha256(data).hexdigest() != lease.digest:
            raise failure(409, "MISMATCH", "Document content changed")
        return Response(data, media_type=doc["mime"])

    @router.post("/renew", status_code=204)
    def renew(lease: Lease) -> None:
        step("renew", lease)

    @router.post("/fail", status_code=204)
    def fail(body: Failed) -> None:
        if body.reason in ("TIMEOUT", "TRANSIENT"):
            with engine.begin() as conn:
                if not conn.scalar(
                    sa.text("""SELECT ledgerflow.retry_attempt(:org,:worker,:job_id,
                    :attempt,:lease_id,:digest,:reason,:retry_after)"""),
                    identity | body.model_dump(),
                ):
                    raise failure(409, "LEASE", "Inactive or outdated job attempt")
            return
        step("fail", body)

    async def payload(request: Request) -> Completed:
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_BODY:
                raise failure(413, "LIMIT", "Result exceeds limit")
            data.extend(chunk)
        try:
            return Completed.model_validate_json(data)
        except ValidationError:
            raise failure(422, "INVALID_RESULT", "Invalid extraction result") from None

    @router.post("/complete", status_code=204)
    def complete(body: Completed = Depends(payload)) -> None:
        step("complete", body, validated_pages(body))

    return router
