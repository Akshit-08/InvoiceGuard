"""Private upload reservations and durable dispatch intent."""

import sqlalchemy as sa
from alembic import op

revision = "0004_documents"
down_revision = "0003_workspaces"


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("organization_id", sa.Uuid, primary_key=True),
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("creator", sa.Uuid, nullable=False),
        sa.Column("request_key", sa.Uuid, nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("mime", sa.String(32), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("job_id", sa.Uuid),
        sa.Column("cleaned", sa.Boolean, server_default=sa.false(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "creator"],
            ["ledgerflow.memberships.organization_id", "ledgerflow.memberships.user_id"],
        ),
        sa.UniqueConstraint("organization_id", "creator", "request_key"),
        sa.CheckConstraint(
            "size BETWEEN 1 AND 10000000 AND digest ~ '^[0-9a-f]{64}$'", name="content"
        ),
        sa.CheckConstraint("job_id IS NULL OR NOT cleaned", name="retained"),
        schema="ledgerflow",
    )
    op.execute("ALTER TABLE ledgerflow.documents ENABLE ROW LEVEL SECURITY")
    scope = "organization_id = NULLIF(current_setting('lf.org',true),'')::uuid"
    writer = f"""{scope} AND creator = NULLIF(current_setting('lf.actor',true),'')::uuid
       AND ledgerflow.my_roles() && ARRAY['admin','accountant']::text[]"""
    op.execute(f"""CREATE POLICY doc_read ON ledgerflow.documents FOR SELECT USING (
        {scope} AND ledgerflow.my_roles() && ARRAY['admin','accountant','auditor']::text[])""")
    op.execute(f"""CREATE POLICY doc_insert ON ledgerflow.documents FOR INSERT WITH CHECK (
        {writer} AND job_id IS NULL AND NOT cleaned)""")
    op.execute(f"""CREATE POLICY doc_finalize ON ledgerflow.documents FOR UPDATE USING (
        {writer} AND job_id IS NULL AND NOT cleaned AND expires_at > clock_timestamp())
        WITH CHECK ({writer} AND job_id IS NOT NULL AND expires_at > clock_timestamp())""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN IF EXISTS (SELECT FROM ledgerflow.documents) THEN
       RAISE EXCEPTION 'Refusing to drop nonempty document history';
       END IF; END $$""")
    op.drop_table("documents", schema="ledgerflow")
