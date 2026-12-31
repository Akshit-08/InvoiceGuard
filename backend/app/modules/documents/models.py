from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.ledgerflow_db import LedgerFlowBase


class Document(LedgerFlowBase):
    __tablename__ = "documents"
    __table_args__ = (
        sa.ForeignKeyConstraint(
            ["organization_id", "creator"],
            ["ledgerflow.memberships.organization_id", "ledgerflow.memberships.user_id"],
        ),
        sa.UniqueConstraint("organization_id", "creator", "request_key"),
        sa.CheckConstraint(
            "size BETWEEN 1 AND 10000000 AND digest ~ '^[0-9a-f]{64}$'", name="content"
        ),
        sa.CheckConstraint("job_id IS NULL OR NOT cleaned", name="retained"),
    )
    organization_id: Mapped[UUID] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(primary_key=True)
    creator: Mapped[UUID]
    request_key: Mapped[UUID]
    name: Mapped[str] = mapped_column(sa.String(120))
    mime: Mapped[str] = mapped_column(sa.String(32))
    size: Mapped[int]
    digest: Mapped[str] = mapped_column(sa.String(64))
    created_at: Mapped[datetime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    job_id: Mapped[UUID | None]
    cleaned: Mapped[bool] = mapped_column(server_default=sa.false())

    @property
    def object_key(self) -> str:
        return f"{self.organization_id}/{self.id}"
