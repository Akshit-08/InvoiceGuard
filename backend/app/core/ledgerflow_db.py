"""PostgreSQL-only metadata. Never import the legacy SQLite engine here."""

import os

from sqlalchemy import MetaData
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import DeclarativeBase

SCHEMA = "ledgerflow"


class LedgerFlowBase(DeclarativeBase):
    metadata = MetaData(
        schema=SCHEMA,
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
        },
    )


def migration_url() -> URL:
    """Never fall back to DATABASE_URL, .env or an implicit database."""
    value = os.environ.get("LEDGERFLOW_MIGRATION_URL", "").strip()
    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise ValueError("Set LEDGERFLOW_MIGRATION_URL to a PostgreSQL URL") from None
    if url.drivername not in {"postgresql", "postgresql+psycopg"} or not url.database:
        raise ValueError("LEDGERFLOW_MIGRATION_URL must name a PostgreSQL database")
    return url.set(drivername="postgresql+psycopg")
