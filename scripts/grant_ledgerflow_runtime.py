"""Grant LF-004 access to a separately provisioned, unprivileged login."""

import argparse

import sqlalchemy as sa
from psycopg import sql

from backend.app.core.ledgerflow_db import migration_url


def grant_runtime(conn: sa.Connection, role: str) -> None:
    restricted = conn.scalar(
        sa.text("""
        SELECT rolcanlogin AND NOT (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole)
          AND NOT pg_has_role(rolname, current_user, 'MEMBER')
        FROM pg_roles WHERE rolname=:role
    """),
        {"role": role},
    )
    if not restricted:
        raise ValueError(
            "Provide an existing dedicated non-owner login with no elevated privileges"
        )
    for privileges in (
        "USAGE ON SCHEMA ledgerflow",
        "SELECT, INSERT ON ledgerflow.policy_versions, ledgerflow.policy_events",
        "SELECT, INSERT ON ledgerflow.invoice_reviews, ledgerflow.shadow_entries",
        "SELECT ON ledgerflow.job_replays",
        "EXECUTE ON FUNCTION ledgerflow.replay_job(uuid,integer,uuid)",
        "EXECUTE ON FUNCTION ledgerflow.recover_jobs(uuid)",
        "EXECUTE ON FUNCTION ledgerflow.retry_attempt(uuid,uuid,uuid,integer,uuid,text,text,integer)",
        "EXECUTE ON FUNCTION ledgerflow.worker_heartbeat(uuid,uuid)",
        "EXECUTE ON FUNCTION ledgerflow.processing_availability(uuid)",
        "SELECT ON ledgerflow.job_results",
        "EXECUTE ON FUNCTION ledgerflow.claim_job(uuid,uuid)",
        "EXECUTE ON FUNCTION ledgerflow.worker_step(uuid,uuid,uuid,integer,uuid,text,text,text,jsonb,bytea[])",
        "SELECT ON ledgerflow.jobs, ledgerflow.job_events",
        "SELECT, INSERT ON ledgerflow.document_events",
        "SELECT, INSERT ON ledgerflow.import_batches, ledgerflow.vendors, ledgerflow.po_revisions, ledgerflow.po_lines, ledgerflow.po_approvals, ledgerflow.receipt_lines, ledgerflow.budget_entries, ledgerflow.procurement_events",
        "SELECT, INSERT (organization_id,id,creator,request_key,name,mime,size,digest,expires_at,job_id), UPDATE (job_id) ON ledgerflow.documents",
        "SELECT ON ledgerflow.organizations, ledgerflow.memberships, ledgerflow.membership_events",
        "INSERT, UPDATE (roles, active, revision) ON ledgerflow.memberships",
        "EXECUTE ON FUNCTION ledgerflow.submitted_invoice(uuid)",
        "EXECUTE ON FUNCTION ledgerflow.my_roles()",
        "EXECUTE ON FUNCTION ledgerflow.my_workspaces()",
    ):
        statement = sql.SQL("GRANT {} TO {}").format(sql.SQL(privileges), sql.Identifier(role))
        conn.exec_driver_sql(statement.as_string())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role")
    with sa.create_engine(migration_url()).begin() as connection:
        grant_runtime(connection, parser.parse_args().role)
