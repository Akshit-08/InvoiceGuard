"""Workspace-scoped policy versions and append-only finance actions."""

import sqlalchemy as sa
from alembic import op

from backend.app.modules.identity import models  # noqa: F401
from backend.app.modules.policies.schema_v1 import events, versions

revision = "0008_policies"
down_revision = "0007_import_batches"


def upgrade() -> None:
    scope = "organization_id=NULLIF(current_setting('lf.org',true),'')::uuid"
    actor = "actor=NULLIF(current_setting('lf.actor',true),'')::uuid"
    author = "ledgerflow.my_roles() && ARRAY['accountant','finance_head']::text[]"
    for table in (versions, events):
        op.execute(sa.schema.CreateTable(table))
        target = "ledgerflow." + table.name
        op.execute(f"ALTER TABLE {target} ENABLE ROW LEVEL SECURITY")
        op.execute(f"""CREATE POLICY policy_read ON {target} FOR SELECT USING
          ({scope} AND ({author} OR 'auditor'=ANY(ledgerflow.my_roles())))""")
        allowed = author
        if table is events:
            op.execute(
                f"CREATE POLICY admin_audit ON {target} FOR SELECT USING ({scope} AND 'admin'=ANY(ledgerflow.my_roles()))"
            )
            allowed = f"""EXISTS (SELECT FROM ledgerflow.policy_versions p
              WHERE p.organization_id=policy_events.organization_id AND p.id=policy_events.policy_id AND p.version=policy_events.version
              AND ((action IN ('draft','withdraw') AND {author} AND p.actor=policy_events.actor)
                OR (action IN ('review','publish') AND 'finance_head'=ANY(ledgerflow.my_roles())
                    AND p.actor<>policy_events.actor)))"""
        op.execute(
            f"CREATE POLICY policy_write ON {target} FOR INSERT WITH CHECK ({scope} AND {actor} AND {allowed})"
        )


def downgrade() -> None:
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT FROM ledgerflow.policy_versions) THEN
        RAISE EXCEPTION 'Refusing to drop nonempty policy history'; END IF; END $$""")
    for table in (events, versions):
        op.drop_table(table.name, schema="ledgerflow")
