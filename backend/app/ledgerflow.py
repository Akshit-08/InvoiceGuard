"""Dedicated LedgerFlow API. Do not mount the anonymous v1 application here."""

import os
from collections.abc import Awaitable, Callable
from typing import Annotated, Any
from uuid import UUID, uuid4

import jwt
import sqlalchemy as sa
from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app.modules.documents import audit
from backend.app.modules.documents.routes import document_router
from backend.app.modules.documents.storage import Storage
from backend.app.modules.identity.access import (
    GRANTS,
    Role,
    TokenVerifier,
    check_runtime,
)
from backend.app.modules.identity.authorization import authorize, failure
from backend.app.modules.identity.models import Membership, MembershipEvent, Organization
from backend.app.modules.jobs.routes import job_router
from backend.app.modules.jobs.worker import worker_router
from backend.app.modules.policies.routes import policy_router
from backend.app.modules.procurement.routes import procurement_router
from backend.app.modules.review.routes import review_router
from backend.app.schemas.worker import WorkerConfig


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    roles: set[Role] = Field(min_length=1)
    active: bool = Field(strict=True)
    expected_revision: int = Field(ge=0, strict=True)
    reason: str = Field(min_length=1, max_length=300)


def record(row: Membership | MembershipEvent) -> dict[str, Any]:
    return {
        "user_id": row.user_id,
        "roles": row.roles,
        "active": row.active,
        "revision": row.revision,
    }


def runtime_engine(url: sa.URL) -> sa.Engine:
    # Concurrent workspace reads and worker polls share this bounded, lazy pool.
    # Fail checkout before the browser's shortest request deadline.
    return sa.create_engine(
        url.set(drivername="postgresql+psycopg"),
        pool_pre_ping=True,
        hide_parameters=True,
        pool_size=3,
        max_overflow=1,
        pool_timeout=5,
    )


def create_app(
    engine: sa.Engine | None = None,
    verifier: TokenVerifier | None = None,
    storage: Storage | None = None,
    worker: WorkerConfig | None = None,
) -> FastAPI:
    if engine is None:
        url = sa.engine.make_url(os.environ["LEDGERFLOW_RUNTIME_URL"])
        if url.drivername not in ("postgresql", "postgresql+psycopg") or not url.database:
            raise ValueError("A dedicated PostgreSQL runtime URL is required")
        engine = runtime_engine(url)
    verifier = verifier or TokenVerifier(os.environ["LEDGERFLOW_JWT_ISSUER"])
    with Session(engine) as db:
        check_runtime(db)
        if not db.scalar(sa.text("SELECT to_regclass('ledgerflow.job_replays') IS NOT NULL")):
            raise RuntimeError("Upgrade LedgerFlow to 0013_recovery before starting the API")

    return _routes(engine, verifier, storage, worker)


def _routes(
    engine: sa.Engine,
    verifier: TokenVerifier,
    storage: Storage | None,
    worker: WorkerConfig | None = None,
) -> FastAPI:
    app = FastAPI(title="LedgerFlow", version="2.0")
    prefix = "/api/v2/orgs/{org_id}"

    @app.middleware("http")
    async def trace(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        ident = uuid4()
        token = audit.request_id.set(ident)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = str(ident)
            response.headers["Cache-Control"] = "no-store"
            return response
        finally:
            audit.request_id.reset(token)

    @app.exception_handler(StarletteHTTPException)
    def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = (
            exc.detail
            if isinstance(exc.detail, dict)
            else {"code": "HTTP_ERROR", "message": exc.detail, "details": None}
        )
        return JSONResponse(
            {"error": detail},
            status_code=exc.status_code,
            headers={"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return http_error(
            request, failure(422, "INVALID_REQUEST", "Invalid parameters or request body")
        )

    @app.exception_handler(sa.exc.TimeoutError)
    def pool_busy(request: Request, exc: sa.exc.TimeoutError) -> JSONResponse:
        response = http_error(
            request, failure(503, "DATABASE_BUSY", "Database busy. Try again shortly.")
        )
        response.headers["Retry-After"] = "2"
        return response

    @app.exception_handler(Exception)
    def server_error(request: Request, exc: Exception) -> JSONResponse:
        return http_error(request, failure(500, "INTERNAL_ERROR", "Request failed"))

    def authenticate(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
        ],
    ) -> UUID:
        if credentials:
            try:
                return verifier.verify(credentials.credentials)
            except jwt.PyJWKClientConnectionError:
                raise failure(503, "AUTH_UNAVAILABLE", "Identity service unavailable") from None
            except (jwt.PyJWTError, ValueError, TypeError, OverflowError):
                pass
        raise failure(401, "UNAUTHENTICATED", "A valid user token is required")

    Actor = Annotated[UUID, Depends(authenticate)]

    @app.get(
        prefix + "/audit.csv",
        response_class=Response,
        responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
    )
    def audit_export(org_id: UUID, actor: Actor) -> Response:
        with Session(engine) as db, db.begin():
            authorize(db, org_id, actor, "members.audit")
            return audit.export(db, org_id)

    @app.get("/api/v2/me/workspaces")
    def workspaces(actor: Actor) -> list[dict[str, Any]]:
        with Session(engine) as db, db.begin():
            check_runtime(db)
            db.execute(sa.text("SELECT set_config('lf.actor',:actor,true)"), {"actor": str(actor)})
            rows = db.execute(sa.text("SELECT * FROM ledgerflow.my_workspaces()"))
            return [dict(row) for row in rows.mappings()]

    @app.get(prefix)
    def workspace(org_id: UUID, actor: Actor) -> dict[str, Any]:
        with Session(engine) as db, db.begin():
            roles = authorize(db, org_id, actor)
            name = db.scalar(sa.select(Organization.name).where(Organization.id == org_id))
            if not name:
                raise failure(404, "NOT_FOUND", "Workspace unavailable")
            return {
                "id": org_id,
                "name": name,
                "user_id": actor,
                "roles": roles,
                "permissions": sorted(set().union(*(GRANTS[Role(r)] for r in roles))),
            }

    @app.get(prefix + "/members")
    def members(org_id: UUID, actor: Actor, offset: int = 0) -> list[dict[str, Any]]:
        with Session(engine) as db, db.begin():
            authorize(db, org_id, actor, "members.manage")
            return [
                record(m)
                for m in db.scalars(
                    sa.select(Membership)
                    .where(Membership.organization_id == org_id)
                    .order_by(Membership.user_id)
                    .offset(max(offset, 0))
                    .limit(100)
                )
            ]

    @app.put(prefix + "/members/{user_id}")
    def change(
        org_id: UUID,
        user_id: UUID,
        body: Change,
        actor: Actor,
        key: Annotated[UUID, Header(alias="Idempotency-Key")],
    ) -> dict[str, Any]:
        with Session(engine) as db, db.begin():
            # Order competing changes and recheck the acting admin after acquiring the lock.
            db.execute(
                sa.text("SELECT pg_advisory_xact_lock(hashtextextended(:org,0))"),
                {"org": str(org_id)},
            )
            authorize(db, org_id, actor, "members.manage")
            if actor == user_id:
                raise failure(403, "SELF_CHANGE", "Another administrator must change your access")
            roles = sorted(r.value for r in body.roles)
            prior = db.scalar(
                sa.select(MembershipEvent).where(
                    MembershipEvent.organization_id == org_id,
                    MembershipEvent.actor_id == actor,
                    MembershipEvent.request_key == key,
                )
            )
            if prior:
                if (prior.user_id, prior.roles, prior.active, prior.revision, prior.reason) != (
                    user_id,
                    roles,
                    body.active,
                    body.expected_revision + 1,
                    body.reason,
                ):
                    raise failure(409, "KEY_REUSED", "Request key used for a different change")
                return record(prior)

            member = db.get(Membership, (org_id, user_id))
            if (member.revision if member else 0) != body.expected_revision:
                raise failure(409, "STALE_REVISION", "Refresh this membership before editing")
            if not member:
                if not body.active:
                    raise failure(422, "INVALID_REQUEST", "New membership must be active")
                member = Membership(organization_id=org_id, user_id=user_id)
            db.execute(
                sa.text(
                    "SELECT set_config('lf.request_key',:key,true), set_config('lf.reason',:reason,true)"
                ),
                {"key": str(key), "reason": body.reason},
            )
            member.roles = roles
            member.active = body.active
            member.revision = body.expected_revision + 1
            db.add(member)
            db.flush()
            return record(member)

    @app.get(prefix + "/membership-events")
    def events(org_id: UUID, actor: Actor, offset: int = 0) -> list[dict[str, Any]]:
        with Session(engine) as db, db.begin():
            authorize(db, org_id, actor, "members.audit")
            query = (
                sa.select(MembershipEvent)
                .where(MembershipEvent.organization_id == org_id)
                .order_by(
                    MembershipEvent.created_at.desc(),
                    MembershipEvent.user_id,
                    MembershipEvent.revision.desc(),
                )
                .offset(max(offset, 0))
                .limit(100)
            )
            return [
                record(e)
                | {
                    "actor_id": e.actor_id,
                    "request_key": e.request_key,
                    "reason": e.reason,
                    "created_at": e.created_at,
                }
                for e in db.scalars(query)
            ]

    app.include_router(review_router(engine, authenticate), prefix=prefix)
    if worker is not None:
        app.include_router(worker_router(engine, storage, worker))
    app.include_router(job_router(engine, authenticate, worker), prefix=prefix)
    app.include_router(document_router(engine, authenticate, storage), prefix=prefix)
    app.include_router(policy_router(engine, authenticate), prefix=prefix)
    app.include_router(procurement_router(engine, authenticate), prefix=prefix)
    return app
