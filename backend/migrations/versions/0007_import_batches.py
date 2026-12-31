"""Bind a validated CSV preview to its buyer and source."""

import sqlalchemy as sa
from alembic import op

from backend.app.modules.identity import models  # noqa: F401
from backend.app.modules.procurement.import_schema import batches

revision = "0007_import_batches"
down_revision = "0006_document_audit"


def upgrade() -> None:
    op.execute(sa.schema.CreateTable(batches))
    op.execute("ALTER TABLE ledgerflow.import_batches ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY own_batches ON ledgerflow.import_batches USING (
        organization_id=NULLIF(current_setting('lf.org',true),'')::uuid
        AND actor=NULLIF(current_setting('lf.actor',true),'')::uuid
        AND 'buyer'=ANY(ledgerflow.my_roles()))""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT FROM ledgerflow.import_batches) THEN
        RAISE EXCEPTION 'Refusing to drop nonempty import history'; END IF; END $$""")
    op.drop_table("import_batches", schema="ledgerflow")
