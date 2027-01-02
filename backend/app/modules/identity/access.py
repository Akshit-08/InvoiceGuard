"""Authentication and request-scoped authorization for LedgerFlow v2."""

from enum import StrEnum
from urllib.parse import urlsplit
from uuid import UUID

import jwt
import sqlalchemy as sa
from sqlalchemy.orm import Session


class Role(StrEnum):
    ADMIN = "admin"
    BUYER = "buyer"
    RECEIVING = "receiving"
    ACCOUNTANT = "accountant"
    MANAGER = "manager"
    FINANCE_HEAD = "finance_head"
    AUDITOR = "auditor"


GRANTS = {
    Role.ADMIN: {"documents.upload", "documents.read", "members.manage", "members.audit"},
    Role.BUYER: {"orders.submit"},
    Role.RECEIVING: {"receipts.confirm"},
    Role.ACCOUNTANT: {
        "documents.upload",
        "documents.read",
        "policies.read",
        "policies.draft",
        "invoices.correct",
        "invoices.reconcile",
    },
    Role.MANAGER: {"approvals.ordinary", "orders.approve"},
    Role.FINANCE_HEAD: {
        "budgets.allocate",
        "policies.read",
        "policies.draft",
        "policies.publish",
        "approvals.escalated",
    },
    Role.AUDITOR: {"policies.read", "documents.read", "members.audit"},
}


class TokenVerifier:
    def __init__(self, issuer: str) -> None:
        parts = urlsplit(issuer)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.query
            or parts.fragment
            or parts.username
        ):
            raise ValueError("Configure a trusted HTTPS JWT issuer")
        self.issuer = issuer.rstrip("/")
        self.jwks = jwt.PyJWKClient(self.issuer + "/.well-known/jwks.json", timeout=5)

    def verify(self, token: str) -> UUID:
        key = self.jwks.get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["ES256", "RS256"],
            audience="authenticated",
            issuer=self.issuer,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
        if claims.get("role") != "authenticated" or claims.get("is_anonymous", False):
            raise jwt.InvalidTokenError("User session required")
        return UUID(claims["sub"])


def bind_context(session: Session, org_id: UUID, actor: UUID) -> None:
    session.execute(
        sa.text("SELECT set_config('lf.org',:org,true), set_config('lf.actor',:actor,true)"),
        {"org": str(org_id), "actor": str(actor)},
    )


def check_runtime(session: Session) -> None:
    safe = session.scalar(
        sa.text("""
        SELECT NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb)
          AND NOT EXISTS (
              SELECT FROM pg_class c WHERE c.relnamespace = 'ledgerflow'::regnamespace
              AND c.relkind = 'r' AND pg_has_role(current_user,c.relowner,'MEMBER')
          )
          AND NOT has_schema_privilege('ledgerflow','CREATE')
          AND NOT EXISTS (SELECT FROM pg_class c WHERE c.relnamespace='ledgerflow'::regnamespace
             AND c.relkind='r' AND c.relname<>'alembic_version' AND NOT row_security_active(c.oid))
          AND row_security_active('ledgerflow.jobs')
          AND row_security_active('ledgerflow.po_revisions')
          AND row_security_active('ledgerflow.document_events')
          AND row_security_active('ledgerflow.documents')
          AND row_security_active('ledgerflow.memberships')
          AND row_security_active('ledgerflow.organizations')
          AND row_security_active('ledgerflow.membership_events')
        FROM pg_roles WHERE rolname=current_user
    """)
    )
    if not safe:
        raise RuntimeError("A restricted LedgerFlow runtime login with active RLS is required")
