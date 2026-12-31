"""Immutable buyer records scoped by organization."""

import sqlalchemy as sa
from alembic import op

from backend.app.modules.identity import models  # noqa: F401
from backend.app.modules.procurement.schema_v1 import tables

revision = "0005_procurement"
down_revision = "0004_documents"


def upgrade() -> None:
    roles = {
        "vendors": "buyer",
        "po_revisions": "buyer",
        "po_lines": "buyer",
        "po_approvals": "manager",
        "receipt_lines": "receiving",
        "budget_entries": "finance_head",
    }
    for table in tables:
        op.execute(sa.schema.CreateTable(table))
        name = table.name
        target = "ledgerflow." + name
        scope = "organization_id=NULLIF(current_setting('lf.org',true),'')::uuid"
        actor = "actor=NULLIF(current_setting('lf.actor',true),'')::uuid"
        allowed = "ledgerflow.my_roles() && ARRAY['buyer','manager','receiving','finance_head','accountant','auditor','admin']::text[]"
        write = (
            f"'{roles[name]}'=ANY(ledgerflow.my_roles())"
            if name in roles
            else "ledgerflow.my_roles() && ARRAY['buyer','manager','receiving','finance_head']::text[]"
        )
        if name == "po_approvals":
            write += " AND EXISTS (SELECT FROM ledgerflow.po_revisions p WHERE p.organization_id=po_approvals.organization_id AND p.id=po_approvals.order_id AND p.actor<>po_approvals.actor)"
        if name == "po_lines":
            write += " AND EXISTS (SELECT FROM ledgerflow.po_revisions p WHERE p.organization_id=po_lines.organization_id AND p.id=po_lines.order_id AND p.actor=po_lines.actor) AND NOT EXISTS (SELECT FROM ledgerflow.po_approvals a WHERE a.organization_id=po_lines.organization_id AND a.order_id=po_lines.order_id)"
        op.execute(f"ALTER TABLE {target} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY read_records ON {target} FOR SELECT USING ({scope} AND {allowed})"
        )
        op.execute(
            f"CREATE POLICY add_records ON {target} FOR INSERT WITH CHECK ({scope} AND {actor} AND {write})"
        )


def downgrade() -> None:
    for table in reversed(tables):
        op.execute(f"""DO $$ BEGIN IF EXISTS (SELECT FROM ledgerflow.{table.name}) THEN
        RAISE EXCEPTION 'Refusing to drop nonempty procurement records'; END IF; END $$""")
        op.drop_table(table.name, schema="ledgerflow")
