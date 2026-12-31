"""Add the organization root. Application access stays closed until LF-004."""

import sqlalchemy as sa
from alembic import op

revision = "0001_organizations"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_organizations")),
        sa.CheckConstraint("name ~ '[^[:space:]]'", name=op.f("ck_organizations_name_nonblank")),
        schema="ledgerflow",
    )
    op.execute("ALTER TABLE ledgerflow.organizations ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON ledgerflow.organizations FROM PUBLIC")


def downgrade() -> None:
    # Keep the lock until DROP commits so no insert can race the safety check.
    op.execute("LOCK TABLE ledgerflow.organizations IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $guard$
        BEGIN
            IF EXISTS (SELECT FROM ledgerflow.organizations) THEN
                RAISE EXCEPTION 'Refusing to drop nonempty ledgerflow.organizations';
            END IF;
        END
        $guard$
    """)
    op.drop_table("organizations", schema="ledgerflow")
