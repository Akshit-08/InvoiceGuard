"""Immutable replay audit for migration 0013."""

import sqlalchemy as sa

from .schema_v1 import created, metadata, workspace

replays = sa.Table(
    "job_replays",
    metadata,
    workspace(),
    sa.Column("job_id", sa.Uuid, primary_key=True),
    sa.Column("after_attempt", sa.Integer, primary_key=True),
    sa.Column("actor", sa.Uuid, nullable=False),
    sa.Column("request_key", sa.Uuid, nullable=False),
    sa.Column("reason_code", sa.Text, nullable=False),
    created(),
    sa.UniqueConstraint("organization_id", "actor", "request_key"),
    sa.ForeignKeyConstraint(
        ["organization_id", "actor"],
        ["ledgerflow.memberships.organization_id", "ledgerflow.memberships.user_id"],
    ),
    sa.ForeignKeyConstraint(
        ["organization_id", "job_id", "after_attempt"],
        [
            "ledgerflow.job_attempts.organization_id",
            "ledgerflow.job_attempts.job_id",
            "ledgerflow.job_attempts.attempt",
        ],
    ),
)
