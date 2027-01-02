"""Minimized, workspace-scoped history. No document names, grants or raw payloads."""

import csv
import io
from contextvars import ContextVar
from uuid import UUID, uuid4

import sqlalchemy as sa
from fastapi import Response
from sqlalchemy.orm import Session

from backend.app.core.ledgerflow_db import LedgerFlowBase

request_id: ContextVar[UUID] = ContextVar("request_id")

history = sa.Table(
    "document_events",
    LedgerFlowBase.metadata,
    sa.Column("organization_id", sa.Uuid, primary_key=True),
    sa.Column("request_id", sa.Uuid, primary_key=True),
    sa.Column("document_id", sa.Uuid, nullable=False),
    sa.Column("actor", sa.Uuid),
    sa.Column("action", sa.Text, nullable=False),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    ),
    sa.ForeignKeyConstraint(
        ["organization_id", "document_id"],
        ["ledgerflow.documents.organization_id", "ledgerflow.documents.id"],
    ),
    sa.ForeignKeyConstraint(
        ["organization_id", "actor"],
        ["ledgerflow.memberships.organization_id", "ledgerflow.memberships.user_id"],
    ),
    sa.CheckConstraint(
        "(action='cleanup' AND actor IS NULL) OR (actor IS NOT NULL AND action IN ('reserved','verified','download_authorized'))",
        name="event_actor",
    ),
)


def record(
    db: Session | sa.Connection, org: UUID, doc: UUID, actor: UUID | None, action: str
) -> None:
    db.execute(
        history.insert().values(
            organization_id=org,
            document_id=doc,
            actor=actor,
            action=action,
            request_id=request_id.get() if actor else uuid4(),
        )
    )


def safe(value: object) -> str:
    text = "" if value is None else str(value)
    return (
        "'" + text
        if text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\r", "\n", "\t"))
        else text
    )


def export(db: Session, org: UUID) -> Response:
    rows = db.execute(
        sa.text("""
    SELECT organization_id,created_at,request_id,coalesce(actor::text,'cleanup-worker') AS actor,
        'document.'||action AS action,document_id::text AS subject,1 AS revision,
        CASE action WHEN 'reserved' THEN 'Upload requested' WHEN 'verified' THEN 'Integrity and format checks passed'
        WHEN 'cleanup' THEN 'Expired upload' ELSE 'Verified file requested' END AS reason
        FROM ledgerflow.document_events WHERE organization_id=:org
    UNION ALL SELECT organization_id,created_at,request_key,actor_id::text,
        CASE WHEN active THEN 'membership.granted_or_changed' ELSE 'membership.revoked' END,
        user_id::text,revision,reason FROM ledgerflow.membership_events WHERE organization_id=:org
    UNION ALL SELECT organization_id,created_at,request_key,actor::text,action,
        coalesce(payload->>'target',result->>'id'),
        coalesce((result->>'revision')::int,(payload->'body'->>'expected_revision')::int,1),
        payload->>'type' FROM ledgerflow.procurement_events WHERE organization_id=:org
    UNION ALL SELECT e.organization_id,e.created_at,e.request_key,e.actor::text,
        'policy.'||e.action,e.policy_id::text,e.version,e.reason
        FROM ledgerflow.policy_events e WHERE e.organization_id=:org
    UNION ALL SELECT organization_id,created_at,request_key,actor::text,
        'invoice.'||action,document_id::text,revision,reason FROM ledgerflow.invoice_reviews WHERE organization_id=:org
    UNION ALL SELECT organization_id,created_at,request_key,actor::text,
        'shadow.'||kind,id::text,1,reason FROM ledgerflow.shadow_entries WHERE organization_id=:org
    UNION ALL SELECT organization_id,created_at,request_key,actor::text,
        'job.retry',job_id::text,after_attempt,reason_code FROM ledgerflow.job_replays WHERE organization_id=:org
    ORDER BY created_at,request_id,actor
    """),
        {"org": org},
    )
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([*rows.keys(), "notice"])
    for row in rows:
        writer.writerow(
            [
                *(safe(value) for value in row),
                "InvoiceGuard flags anomalies for human review. It does not determine fraud.",
            ]
        )
    return Response(
        output.getvalue(),
        media_type="text/csv",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": "attachment; filename=ledgerflow-audit.csv",
        },
    )
