from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.orm import Session

from .access import GRANTS, Role, bind_context, check_runtime
from .models import Membership


def failure(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, "details": None})


def authorize(db: Session, org_id: UUID, actor: UUID, permission: str | None = None) -> list[str]:
    check_runtime(db)
    bind_context(db, org_id, actor)
    roles = db.scalar(
        sa.select(Membership.roles).where(
            Membership.organization_id == org_id, Membership.user_id == actor, Membership.active
        )
    )
    if not roles:
        raise failure(404, "NOT_FOUND", "Workspace unavailable")
    if permission and not any(permission in GRANTS[Role(r)] for r in roles):
        raise failure(403, "FORBIDDEN", "Insufficient permissions")
    return roles
