"""Operator-only first organization and administrator enrollment."""

import argparse
from uuid import UUID, uuid4

import sqlalchemy as sa

from backend.app.core.ledgerflow_db import migration_url
from backend.app.modules.identity.models import Membership, Organization


def bootstrap(conn: sa.Connection, name: str, first_admin: UUID, operator: UUID) -> UUID:
    """Trust the operator to verify both UUIDs against the configured Auth project."""
    org_id = conn.execute(
        sa.insert(Organization).values(name=name.strip()).returning(Organization.id)
    ).scalar_one()
    conn.execute(
        sa.text(
            "SELECT set_config('lf.actor',:actor,true), set_config('lf.request_key',:key,true), "
            "set_config('lf.reason','Initial administrator enrollment',true)"
        ),
        {"actor": str(operator), "key": str(uuid4())},
    )
    conn.execute(
        sa.insert(Membership).values(organization_id=org_id, user_id=first_admin, roles=["admin"])
    )
    return org_id


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--first-admin", type=UUID, required=True)
    parser.add_argument("--operator", type=UUID, required=True)
    args = parser.parse_args()
    with sa.create_engine(migration_url()).begin() as connection:
        created = bootstrap(connection, args.name, args.first_admin, args.operator)
    print(created)
