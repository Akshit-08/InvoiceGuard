"""Internal review history. No live payments."""

import sqlalchemy as sa
from alembic import op

from backend.app.modules.documents.models import Document  # noqa:F401
from backend.app.modules.identity import models  # noqa:F401
from backend.app.modules.review.schema_v1 import ledger, reviews

revision = "0009_reviews"
down_revision = "0008_policies"


def upgrade() -> None:
    scope = "organization_id=NULLIF(current_setting('lf.org',true),'')::uuid"
    actor = "actor=NULLIF(current_setting('lf.actor',true),'')::uuid"
    readers = "ledgerflow.my_roles() && ARRAY['accountant','manager','finance_head','auditor','admin']::text[]"
    for table in (reviews, ledger):
        op.execute(sa.schema.CreateTable(table))
        target = "ledgerflow." + table.name
        op.execute(f"ALTER TABLE {target} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY review_read ON {target} FOR SELECT USING ({scope} AND {readers})"
        )
        writer = "'finance_head'=ANY(ledgerflow.my_roles())"
        if table is reviews:
            writer = """((action IN ('correct','reconcile','submit','cancel') AND 'accountant'=ANY(ledgerflow.my_roles()))
            OR (action IN ('approve','return','reject','stale') AND ledgerflow.my_roles() && ARRAY['manager','finance_head']::text[])
            OR (action='reverse' AND 'finance_head'=ANY(ledgerflow.my_roles())))"""
        op.execute(
            f"CREATE POLICY review_write ON {target} FOR INSERT WITH CHECK ({scope} AND {actor} AND {writer})"
        )
    # Keep cleanup independent of review-table grants. CASE calls this invoker-only
    # lookup exclusively for verified documents in an approver session.
    op.execute("""CREATE FUNCTION ledgerflow.submitted_invoice(doc uuid) RETURNS boolean
        LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog AS $$
        BEGIN
          RETURN EXISTS(SELECT FROM ledgerflow.invoice_reviews r
            WHERE r.organization_id=NULLIF(current_setting('lf.org',true),'')::uuid
            AND r.document_id=doc AND r.action='submit');
        END $$""")
    op.execute("REVOKE ALL ON FUNCTION ledgerflow.submitted_invoice(uuid) FROM PUBLIC")
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM pg_roles WHERE rolname='lf_cleanup') THEN
        GRANT EXECUTE ON FUNCTION ledgerflow.submitted_invoice(uuid) TO lf_cleanup;
        END IF; END $$""")
    op.execute(f"""CREATE POLICY review_document ON ledgerflow.documents FOR SELECT USING
    (CASE WHEN {scope} AND job_id IS NOT NULL AND ledgerflow.my_roles() && ARRAY['manager','finance_head']::text[]
    THEN ledgerflow.submitted_invoice(id) ELSE false END)""")
    # Only publication events and their immutable rules are needed to recheck decisions.
    op.execute(f"""CREATE POLICY review_recheck ON ledgerflow.policy_events FOR SELECT USING
        ({scope} AND 'manager'=ANY(ledgerflow.my_roles()) AND action='publish')""")
    op.execute(f"""CREATE POLICY review_recheck ON ledgerflow.policy_versions FOR SELECT USING
        ({scope} AND 'manager'=ANY(ledgerflow.my_roles()) AND EXISTS (
         SELECT FROM ledgerflow.policy_events e WHERE e.organization_id=policy_versions.organization_id
         AND e.policy_id=policy_versions.id AND e.action='publish'))""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT FROM ledgerflow.invoice_reviews) OR EXISTS(SELECT FROM ledgerflow.shadow_entries)
    THEN RAISE EXCEPTION 'Refusing to drop nonempty review history'; END IF; END $$""")
    op.execute("DROP POLICY review_document ON ledgerflow.documents")
    op.execute("DROP FUNCTION ledgerflow.submitted_invoice(uuid)")
    for table in ("policy_versions", "policy_events"):
        op.execute(f"DROP POLICY review_recheck ON ledgerflow.{table}")
    for table in (ledger, reviews):
        op.drop_table(table.name, schema="ledgerflow")
