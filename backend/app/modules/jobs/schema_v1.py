"""Immutable metadata for migration 0010. All references include the workspace."""

import sqlalchemy as sa

from backend.app.core.ledgerflow_db import LedgerFlowBase

metadata = LedgerFlowBase.metadata
timestamp = sa.DateTime(timezone=True)
states = "'queued','claimed','extracting','analyzing','retry_wait','complete','failed'"


def workspace() -> sa.Column:
    return sa.Column("organization_id", sa.Uuid, primary_key=True)


def job_ref() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", "job_id"], ["ledgerflow.jobs.organization_id", "ledgerflow.jobs.id"]
    )


def created() -> sa.Column:
    return sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now())


jobs = sa.Table(
    "jobs",
    metadata,
    workspace(),
    sa.Column("id", sa.Uuid, primary_key=True),
    sa.Column("document_id", sa.Uuid, nullable=False),
    sa.Column("document_revision", sa.Integer, nullable=False),
    sa.Column("input_digest", sa.String(64), nullable=False),
    sa.Column("operation", sa.Text, nullable=False),
    sa.Column("pipeline_version", sa.Text, nullable=False),
    sa.Column("status", sa.Text, nullable=False, server_default="queued"),
    sa.Column("attempt_count", sa.Integer, nullable=False, server_default="0"),
    sa.Column("ready_at", timestamp, nullable=False, server_default=sa.func.now()),
    sa.Column("completed_at", timestamp),
    created(),
    sa.ForeignKeyConstraint(
        ["organization_id", "document_id"],
        ["ledgerflow.documents.organization_id", "ledgerflow.documents.id"],
    ),
    sa.UniqueConstraint(
        "organization_id",
        "document_id",
        "document_revision",
        "operation",
        "pipeline_version",
        name="uq_jobs_input_version",
    ),
    sa.CheckConstraint(
        "document_revision > 0 AND attempt_count >= 0 AND input_digest ~ '^[0-9a-f]{64}$'",
        name="input",
    ),
    sa.CheckConstraint(f"status IN ({states})", name="status"),
    sa.Index("ix_jobs_ready", "status", "ready_at", "organization_id", "id"),
)

attempts = sa.Table(
    "job_attempts",
    metadata,
    workspace(),
    sa.Column("job_id", sa.Uuid, primary_key=True),
    sa.Column("attempt", sa.Integer, primary_key=True),
    sa.Column("worker_id", sa.Uuid, nullable=False),
    sa.Column("lease_id", sa.Uuid, nullable=False),
    sa.Column("lease_expires_at", timestamp, nullable=False),
    sa.Column("finished_at", timestamp),
    sa.Column("error_code", sa.String(64)),
    created(),
    job_ref(),
    sa.CheckConstraint("attempt > 0 AND lease_expires_at > created_at", name="lease"),
    sa.Index(
        "uq_job_attempts_active",
        "organization_id",
        "job_id",
        unique=True,
        postgresql_where=sa.text("finished_at IS NULL"),
    ),
    sa.Index(
        "ix_job_attempts_expiry",
        "lease_expires_at",
        postgresql_where=sa.text("finished_at IS NULL"),
    ),
)

events = sa.Table(
    "job_events",
    metadata,
    workspace(),
    sa.Column("job_id", sa.Uuid, primary_key=True),
    sa.Column("sequence", sa.Integer, primary_key=True),
    sa.Column("status", sa.Text, nullable=False),
    sa.Column("attempt", sa.Integer),
    sa.Column("reason_code", sa.String(64)),
    created(),
    job_ref(),
    sa.ForeignKeyConstraint(
        ["organization_id", "job_id", "attempt"],
        [
            "ledgerflow.job_attempts.organization_id",
            "ledgerflow.job_attempts.job_id",
            "ledgerflow.job_attempts.attempt",
        ],
    ),
    sa.CheckConstraint(f"sequence > 0 AND status IN ({states})", name="stage"),
)

outbox = sa.Table(
    "outbox",
    metadata,
    workspace(),
    sa.Column("job_id", sa.Uuid, primary_key=True),
    sa.Column("ready_at", timestamp, nullable=False, server_default=sa.func.now()),
    sa.Column("dispatched_at", timestamp),
    created(),
    job_ref(),
    sa.Index(
        "ix_outbox_pending",
        "ready_at",
        "organization_id",
        "job_id",
        postgresql_where=sa.text("dispatched_at IS NULL"),
    ),
)

keys = sa.Table(
    "idempotency_records",
    metadata,
    workspace(),
    sa.Column("actor", sa.Uuid, primary_key=True),
    sa.Column("operation", sa.Text, primary_key=True),
    sa.Column("request_key", sa.Uuid, primary_key=True),
    sa.Column("job_id", sa.Uuid, nullable=False),
    created(),
    job_ref(),
    sa.ForeignKeyConstraint(
        ["organization_id", "actor"],
        ["ledgerflow.memberships.organization_id", "ledgerflow.memberships.user_id"],
    ),
)

tables = (jobs, attempts, events, outbox, keys)
