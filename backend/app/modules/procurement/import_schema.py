from .schema_v1 import field, record, unique

batches = record(
    "import_batches",
    field("fingerprint"),
    field("source_hash"),
    field("kind"),
    unique("actor", "fingerprint"),
)
