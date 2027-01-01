"""Append-only invoice revisions and shadow budget entries."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from backend.app.modules.procurement.schema_v1 import field, record, ref, unique

reviews = record(
    "invoice_reviews",
    field("document_id", sa.Uuid),
    ref("document_id", "documents"),
    field("revision", sa.Integer),
    field("action"),
    field("status"),
    field("reason"),
    field("request_key", sa.Uuid),
    field("request_hash"),
    field("snapshot", JSONB),
    unique("document_id", "revision"),
    unique("actor", "request_key"),
    sa.CheckConstraint("revision>0", name="review_revision"),
)
ledger = record(
    "shadow_entries",
    field("reference"),
    field("request_key", sa.Uuid),
    field("order_id", sa.Uuid),
    sa.ForeignKeyConstraint(
        ["organization_id", "order_id"],
        ["ledgerflow.po_approvals.organization_id", "ledgerflow.po_approvals.order_id"],
    ),
    field("period"),
    field("kind"),
    field("amount", sa.Numeric(16, 2)),
    field("reason"),
    unique("reference"),
    unique("actor", "request_key"),
    sa.CheckConstraint(
        "amount>0 AND kind IN ('spend','reserve','release','increase','decrease')",
        name="entry_valid",
    ),
)
