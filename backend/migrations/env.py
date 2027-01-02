"""Alembic environment scoped to LedgerFlow, independent of InvoiceGuard v1."""

from typing import Any

import sqlalchemy as sa
from alembic import context

from backend.app.core.ledgerflow_db import SCHEMA, LedgerFlowBase, migration_url
from backend.app.modules.documents.audit import history  # noqa: F401
from backend.app.modules.documents.models import Document  # noqa: F401
from backend.app.modules.identity import models  # noqa: F401  (register metadata)
from backend.app.modules.jobs import heartbeat_v1, recovery_v1, results_v1  # noqa: F401
from backend.app.modules.jobs import schema_v1 as job_schema  # noqa: F401
from backend.app.modules.policies import schema_v1 as policy_schema  # noqa: F401
from backend.app.modules.procurement import import_schema, schema_v1  # noqa: F401
from backend.app.modules.review import schema_v1 as review_schema  # noqa: F401


def include_name(name: str | None, type_: str, parent_names: dict[str, Any]) -> bool:
    if type_ == "schema":
        return name == SCHEMA
    if type_ == "table":
        return parent_names.get("schema_name") == SCHEMA
    return True


def migrate(connection: sa.Connection | None = None) -> None:
    context.configure(
        connection=connection,
        dialect_name="postgresql",
        target_metadata=LedgerFlowBase.metadata,
        version_table_schema=SCHEMA,
        include_schemas=True,
        include_name=include_name,
        compare_type=True,
        compare_server_default=True,
        literal_binds=connection is None,
    )
    with context.begin_transaction():
        # The namespace must exist before Alembic can create its version table.
        context.execute(sa.schema.CreateSchema(SCHEMA, if_not_exists=True))
        context.run_migrations()


if context.is_offline_mode():
    migrate()
else:
    engine = sa.create_engine(migration_url(), poolclass=sa.pool.NullPool)
    with engine.connect() as conn:
        migrate(conn)
