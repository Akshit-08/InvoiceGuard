"""Frozen LF-006 table definitions. Keep immutable for revision 0005."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from backend.app.core.ledgerflow_db import LedgerFlowBase


def record(name: str, *fields: sa.schema.SchemaItem) -> sa.Table:
    return sa.Table(
        name,
        LedgerFlowBase.metadata,
        sa.Column("organization_id", sa.Uuid, primary_key=True),
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("actor", sa.Uuid, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "actor"],
            ["ledgerflow.memberships.organization_id", "ledgerflow.memberships.user_id"],
        ),
        *fields,
    )


def ref(column: str, table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", column],
        [f"ledgerflow.{table}.organization_id", f"ledgerflow.{table}.id"],
    )


def field(name: str, kind: sa.types.TypeEngine | type[sa.types.TypeEngine] = sa.Text) -> sa.Column:
    return sa.Column(name, kind, nullable=False)


def unique(*names: str) -> sa.UniqueConstraint:
    return sa.UniqueConstraint("organization_id", *names)


events = record(
    "procurement_events",
    field("request_key", sa.Uuid),
    field("action"),
    field("payload", JSONB),
    field("result", JSONB),
    unique("actor", "request_key"),
)
vendors = record("vendors", field("code"), field("name"), unique("code"))
orders = record(
    "po_revisions",
    field("number"),
    field("revision", sa.Integer),
    field("vendor_id", sa.Uuid),
    ref("vendor_id", "vendors"),
    field("department"),
    field("category"),
    field("currency"),
    unique("number", "revision"),
    sa.CheckConstraint("revision>0 AND currency='INR'", name="valid_order"),
)
lines = record(
    "po_lines",
    field("order_id", sa.Uuid),
    ref("order_id", "po_revisions"),
    field("position", sa.Integer),
    field("sku"),
    field("description"),
    field("unit"),
    field("quantity", sa.Numeric(18, 6)),
    field("unit_price", sa.Numeric(16, 4)),
    unique("order_id", "position"),
    unique("order_id", "id"),
    sa.CheckConstraint("quantity>0 AND unit_price>=0 AND position>0", name="valid_line"),
)
approvals = record(
    "po_approvals", field("order_id", sa.Uuid), ref("order_id", "po_revisions"), unique("order_id")
)
receipts = record(
    "receipt_lines",
    field("number"),
    field("order_id", sa.Uuid),
    field("line_id", sa.Uuid),
    field("received_on", sa.Date),
    field("kind"),
    field("quantity", sa.Numeric(18, 6)),
    sa.ForeignKeyConstraint(
        ["organization_id", "order_id"],
        ["ledgerflow.po_approvals.organization_id", "ledgerflow.po_approvals.order_id"],
    ),
    sa.ForeignKeyConstraint(
        ["organization_id", "order_id", "line_id"],
        [
            "ledgerflow.po_lines.organization_id",
            "ledgerflow.po_lines.order_id",
            "ledgerflow.po_lines.id",
        ],
    ),
    unique("number", "line_id"),
    sa.CheckConstraint("quantity>0 AND kind IN ('accept','return')", name="valid_receipt"),
)
budgets = record(
    "budget_entries",
    field("reference"),
    field("department"),
    field("category"),
    field("period"),
    field("currency"),
    field("amount", sa.Numeric(16, 2)),
    unique("reference"),
    sa.CheckConstraint("amount>0 AND currency='INR'", name="valid_allocation"),
)

tables = (events, vendors, orders, approvals, lines, receipts, budgets)
