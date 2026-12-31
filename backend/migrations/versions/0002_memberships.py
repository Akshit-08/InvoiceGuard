"""Tenant access, scoped membership changes and immutable actor attribution."""

from alembic import op

revision = "0002_memberships"
down_revision = "0001_organizations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE ledgerflow.memberships (
            organization_id uuid NOT NULL REFERENCES ledgerflow.organizations(id),
            user_id uuid NOT NULL,
            roles text[] NOT NULL,
            active boolean NOT NULL DEFAULT true,
            revision integer NOT NULL DEFAULT 1,
            PRIMARY KEY (organization_id, user_id),
            CONSTRAINT ck_memberships_positive_revision CHECK (revision > 0),
            CONSTRAINT ck_memberships_known_roles CHECK (
                cardinality(roles) > 0 AND array_position(roles, NULL) IS NULL
                AND roles <@ ARRAY['admin','buyer','receiving','accountant','manager','finance_head','auditor']::text[]
            )
        )
    """)
    op.execute("""
        CREATE TABLE ledgerflow.membership_events (
            organization_id uuid NOT NULL, user_id uuid NOT NULL, revision integer NOT NULL,
            actor_id uuid NOT NULL, request_key uuid NOT NULL, reason varchar(300) NOT NULL,
            roles text[] NOT NULL, active boolean NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (organization_id,user_id,revision),
            CONSTRAINT uq_membership_events_organization_id_actor_id_request_key
                UNIQUE (organization_id,actor_id,request_key),
            FOREIGN KEY (organization_id,user_id)
                REFERENCES ledgerflow.memberships(organization_id,user_id)
        )
    """)
    for table in ("memberships", "membership_events"):
        op.execute(f"ALTER TABLE ledgerflow.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"REVOKE ALL ON ledgerflow.{table} FROM PUBLIC")

    # Only the current actor's own roles can be queried. The table owner avoids
    # self-referential RLS recursion. No caller-supplied organization or actor.
    op.execute("""
        CREATE FUNCTION ledgerflow.my_roles() RETURNS text[]
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
            SELECT roles FROM ledgerflow.memberships WHERE active
              AND organization_id = NULLIF(current_setting('lf.org',true),'')::uuid
              AND user_id = NULLIF(current_setting('lf.actor',true),'')::uuid
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION ledgerflow.my_roles() FROM PUBLIC")
    org = "NULLIF(current_setting('lf.org',true),'')::uuid"
    actor = "NULLIF(current_setting('lf.actor',true),'')::uuid"
    admin = "'admin' = ANY(ledgerflow.my_roles())"
    op.execute(f"""CREATE POLICY org_view ON ledgerflow.organizations FOR SELECT
        USING (id = {org} AND ledgerflow.my_roles() IS NOT NULL)""")
    op.execute(f"""CREATE POLICY member_view ON ledgerflow.memberships FOR SELECT
        USING (organization_id = {org} AND ((user_id = {actor} AND active) OR {admin}))""")
    write = f"organization_id = {org} AND user_id <> {actor} AND {admin}"
    op.execute(f"""CREATE POLICY member_add ON ledgerflow.memberships FOR INSERT
        WITH CHECK ({write} AND active AND revision = 1)""")
    op.execute(f"""CREATE POLICY member_edit ON ledgerflow.memberships FOR UPDATE
        USING ({write}) WITH CHECK ({write})""")
    op.execute(f"""CREATE POLICY event_view ON ledgerflow.membership_events FOR SELECT
        USING (organization_id = {org} AND ledgerflow.my_roles() && ARRAY['admin','auditor']::text[])""")
    op.execute("""
        CREATE FUNCTION ledgerflow.record_membership() RETURNS trigger
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
        BEGIN
            IF TG_OP = 'UPDATE' AND NEW.revision <> OLD.revision + 1 THEN
                RAISE EXCEPTION 'Expected next membership revision';
            END IF;
            INSERT INTO ledgerflow.membership_events
                (organization_id,user_id,revision,actor_id,request_key,reason,roles,active)
            VALUES (NEW.organization_id,NEW.user_id,NEW.revision,
                    NULLIF(current_setting('lf.actor',true),'')::uuid,
                    NULLIF(current_setting('lf.request_key',true),'')::uuid,
                    NULLIF(btrim(current_setting('lf.reason',true)),''),
                    NEW.roles,NEW.active);
            RETURN NEW;
        END
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION ledgerflow.record_membership() FROM PUBLIC")
    op.execute("""CREATE TRIGGER record_membership AFTER INSERT OR UPDATE ON ledgerflow.memberships
        FOR EACH ROW EXECUTE FUNCTION ledgerflow.record_membership()""")


def downgrade() -> None:
    op.execute(
        "LOCK TABLE ledgerflow.memberships, ledgerflow.membership_events IN ACCESS EXCLUSIVE MODE"
    )
    op.execute("""DO $$
        BEGIN
          IF EXISTS (SELECT FROM ledgerflow.memberships) OR EXISTS (SELECT FROM ledgerflow.membership_events)
          THEN RAISE EXCEPTION 'Refusing to drop nonempty membership history'; END IF;
        END $$""")
    op.execute("DROP POLICY org_view ON ledgerflow.organizations")
    op.execute("DROP TABLE ledgerflow.membership_events")
    op.execute("DROP TABLE ledgerflow.memberships")
    op.execute("DROP FUNCTION ledgerflow.record_membership()")
    op.execute("DROP FUNCTION ledgerflow.my_roles()")
