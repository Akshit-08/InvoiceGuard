"""Workspace-scoped progress for accepted uploads. Never expose grants or lease IDs."""

from collections.abc import Callable
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.modules.documents.models import Document
from backend.app.modules.identity.authorization import authorize, failure
from backend.app.schemas.worker import WorkerConfig

from .schema_v1 import events, jobs

Stage = Literal["queued", "claimed", "extracting", "analyzing", "retry_wait", "complete", "failed"]


class JobStatus(BaseModel):
    id: UUID
    document_id: UUID
    operation: str
    pipeline_version: str
    status: Stage
    attempt_count: int
    created_at: datetime
    completed_at: datetime | None


class JobEvent(BaseModel):
    sequence: int
    status: Stage
    attempt: int | None
    reason_code: str | None
    created_at: datetime


class Availability(BaseModel):
    status: Literal["online", "busy", "offline", "unregistered", "unknown"]


class ProcessingJob(BaseModel):
    document_id: UUID
    job_id: UUID
    status: Stage
    attempt_count: int
    updated_at: datetime
    reason_code: str | None


class Replay(BaseModel):
    expected_attempt: int = Field(ge=1, le=2147483647)


class ProcessingStatus(Availability):
    jobs: list[ProcessingJob]


def job_router(
    engine: sa.Engine, authenticate: Callable[..., UUID], worker: WorkerConfig | None
) -> APIRouter:
    router = APIRouter()
    Actor = Annotated[UUID, Depends(authenticate)]

    def worker_status(db: Session, org_id: UUID) -> Availability:
        if worker is None or org_id != worker.organization_id:
            return Availability(status="unregistered")
        status = db.scalar(
            sa.text("SELECT ledgerflow.processing_availability(:worker)"),
            {"worker": worker.worker_id},
        )
        return Availability(status=status or "unregistered")

    @router.get("/processing/availability")
    def availability(org_id: UUID, actor: Actor) -> Availability:
        with Session(engine) as db, db.begin():
            authorize(db, org_id, actor, "documents.read")
            return worker_status(db, org_id)

    @router.get("/processing/status")
    def processing(org_id: UUID, actor: Actor) -> ProcessingStatus:
        # Fetch the current job and latest event per document in one query.
        with Session(engine) as db, db.begin():
            authorize(db, org_id, actor, "documents.read")
            latest = (
                sa.select(events.c.created_at, events.c.reason_code)
                .where(
                    events.c.organization_id == jobs.c.organization_id, events.c.job_id == jobs.c.id
                )
                .order_by(events.c.sequence.desc())
                .limit(1)
                .correlate(jobs)
                .lateral()
            )
            query = (
                sa.select(
                    jobs.c.document_id,
                    jobs.c.id.label("job_id"),
                    jobs.c.status,
                    jobs.c.attempt_count,
                    latest.c.created_at.label("updated_at"),
                    latest.c.reason_code,
                )
                .select_from(jobs)
                .join(
                    Document,
                    sa.and_(
                        Document.organization_id == jobs.c.organization_id,
                        Document.id == jobs.c.document_id,
                        Document.job_id == jobs.c.id,
                    ),
                )
                .join(latest, sa.true())
                .where(jobs.c.organization_id == org_id)
                .order_by(jobs.c.id)
            )
            rows = [ProcessingJob.model_validate(row) for row in db.execute(query).mappings()]
            return ProcessingStatus(status=worker_status(db, org_id).status, jobs=rows)

    def lookup(db: Session, org: UUID, actor: UUID, job_id: UUID) -> JobStatus:
        authorize(db, org, actor, "documents.read")
        row = (
            db.execute(
                sa.select(*(jobs.c[name] for name in JobStatus.model_fields)).where(
                    jobs.c.organization_id == org, jobs.c.id == job_id
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            raise failure(404, "NOT_FOUND", "Job unavailable")
        return JobStatus.model_validate(row)

    @router.post("/jobs/{job_id}/retry", status_code=202)
    def retry(
        org_id: UUID,
        job_id: UUID,
        actor: Actor,
        body: Replay,
        idempotency_key: Annotated[UUID, Header()],
    ) -> JobStatus:
        with Session(engine) as db, db.begin():
            authorize(db, org_id, actor, "documents.upload")
            lookup(db, org_id, actor, job_id)
            if not db.scalar(
                sa.text("SELECT ledgerflow.replay_job(:job,:n,:key)"),
                {"job": job_id, "n": body.expected_attempt, "key": idempotency_key},
            ):
                raise failure(
                    409, "RETRY_UNAVAILABLE", "Job cannot be retried. Refresh its status."
                )
            return lookup(db, org_id, actor, job_id)

    @router.get("/jobs/{job_id}")
    def status(org_id: UUID, job_id: UUID, actor: Actor) -> JobStatus:
        with Session(engine) as db, db.begin():
            return lookup(db, org_id, actor, job_id)

    @router.get("/jobs/{job_id}/events")
    def history(org_id: UUID, job_id: UUID, actor: Actor) -> list[JobEvent]:
        with Session(engine) as db, db.begin():
            lookup(db, org_id, actor, job_id)
            query = (
                sa.select(*(events.c[name] for name in JobEvent.model_fields))
                .where(events.c.organization_id == org_id, events.c.job_id == job_id)
                .order_by(events.c.sequence)
            )
            return [JobEvent.model_validate(row) for row in db.execute(query).mappings()]

    return router
