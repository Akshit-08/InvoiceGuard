"""Maintenance task. Wait beyond the last possible two-hour upload grant."""

import sqlalchemy as sa

from .models import Document
from .storage import Storage


def cleanup(engine: sa.Engine, storage: Storage) -> int:
    with engine.connect() as conn:
        expired = conn.execute(
            sa.select(Document.organization_id, Document.id)
            .where(
                Document.expires_at < sa.func.now() - sa.text("interval '3 hours'"),
                Document.job_id.is_(None),
                ~Document.cleaned,
            )
            .order_by(Document.expires_at)
            .limit(100)
        ).all()
    for org, doc in expired:
        storage.delete(f"{org}/{doc}")
        with engine.begin() as conn:
            conn.execute(
                sa.update(Document)
                .filter_by(organization_id=org, id=doc, job_id=None)
                .values(cleaned=True)
            )
    return len(expired)
