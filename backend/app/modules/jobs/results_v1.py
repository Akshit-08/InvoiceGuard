"""Private review artifacts. One immutable result per job."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from backend.app.core.ledgerflow_db import LedgerFlowBase

results = sa.Table(
    "job_results",
    LedgerFlowBase.metadata,
    sa.Column("organization_id", sa.Uuid, primary_key=True),
    sa.Column("job_id", sa.Uuid, primary_key=True),
    sa.Column("document_id", sa.Uuid, nullable=False),
    sa.Column("attempt", sa.Integer, nullable=False),
    sa.Column("extraction", JSONB, nullable=False),
    sa.Column("previews", ARRAY(sa.LargeBinary), nullable=False),
    sa.Column(
        "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
    ),
    sa.ForeignKeyConstraint(
        ["organization_id", "job_id", "attempt"],
        [
            "ledgerflow.job_attempts.organization_id",
            "ledgerflow.job_attempts.job_id",
            "ledgerflow.job_attempts.attempt",
        ],
    ),
    sa.ForeignKeyConstraint(
        ["organization_id", "document_id"],
        ["ledgerflow.documents.organization_id", "ledgerflow.documents.id"],
    ),
    sa.CheckConstraint(
        "cardinality(previews) BETWEEN 1 AND 10 AND cardinality(previews) = (extraction->>'pages')::integer",
        name="pages",
    ),
)
