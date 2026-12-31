"""The root of the future organization-owned records."""

from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.ledgerflow_db import LedgerFlowBase


class Organization(LedgerFlowBase):
    __tablename__ = "organizations"
    __table_args__ = (sa.CheckConstraint("name ~ '[^[:space:]]'", name="name_nonblank"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=sa.text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column(sa.String(200))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )


class Membership(LedgerFlowBase):
    __tablename__ = "memberships"
    __table_args__ = (
        sa.CheckConstraint("revision > 0", name="positive_revision"),
        sa.CheckConstraint(
            "cardinality(roles) > 0 AND array_position(roles, NULL) IS NULL AND roles <@ ARRAY['admin','buyer','receiving','accountant','manager','finance_head','auditor']::text[]",
            name="known_roles",
        ),
    )
    organization_id: Mapped[UUID] = mapped_column(
        sa.ForeignKey("ledgerflow.organizations.id"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    roles: Mapped[list[str]] = mapped_column(ARRAY(sa.Text))
    active: Mapped[bool] = mapped_column(sa.Boolean, server_default=sa.true())
    revision: Mapped[int] = mapped_column(server_default=sa.text("1"))


class MembershipEvent(LedgerFlowBase):
    __tablename__ = "membership_events"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["ledgerflow.memberships.organization_id", "ledgerflow.memberships.user_id"],
        ),
        sa.UniqueConstraint("organization_id", "actor_id", "request_key"),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[UUID]
    request_key: Mapped[UUID]
    reason: Mapped[str] = mapped_column(sa.String(300))
    roles: Mapped[list[str]] = mapped_column(ARRAY(sa.Text))
    active: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
