"""One server-timed heartbeat per workspace and paired worker."""

import sqlalchemy as sa

from backend.app.core.ledgerflow_db import LedgerFlowBase

heartbeats = sa.Table(
    "worker_heartbeats",
    LedgerFlowBase.metadata,
    sa.Column(
        "organization_id", sa.Uuid, sa.ForeignKey("ledgerflow.organizations.id"), primary_key=True
    ),
    sa.Column("worker_id", sa.Uuid, primary_key=True),
    sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
)
