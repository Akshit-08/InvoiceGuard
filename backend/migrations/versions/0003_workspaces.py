"""Discover only active workspaces for the verified actor."""

from alembic import op

revision = "0003_workspaces"
down_revision = "0002_memberships"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION ledgerflow.my_workspaces()
        RETURNS TABLE(id uuid, name text)
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
            SELECT o.id, o.name::text
            FROM ledgerflow.memberships m
            JOIN ledgerflow.organizations o ON o.id = m.organization_id
            WHERE m.active AND m.user_id = NULLIF(current_setting('lf.actor',true),'')::uuid
            ORDER BY o.name, o.id
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION ledgerflow.my_workspaces() FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP FUNCTION ledgerflow.my_workspaces()")
