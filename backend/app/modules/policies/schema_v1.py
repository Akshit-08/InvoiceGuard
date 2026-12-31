"""Immutable policy content and lifecycle events for migration 0008."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from backend.app.modules.procurement.schema_v1 import field, record, ref, unique

versions = record(
    "policy_versions",
    field("version", sa.Integer),
    field("rule", JSONB),
    field("source_hash"),
    sa.Column("replaces", sa.Uuid),
    ref("replaces", "policy_versions"),
    sa.CheckConstraint("version>0", name="positive_version"),
)
events = record(
    "policy_events",
    field("version", sa.Integer),
    field("policy_id", sa.Uuid),
    ref("policy_id", "policy_versions"),
    field("action"),
    field("request_key", sa.Uuid),
    field("reason"),
    unique("actor", "request_key"),
    unique("policy_id", "action"),
    sa.CheckConstraint("action IN ('draft','review','publish','withdraw')", name="policy_action"),
)
