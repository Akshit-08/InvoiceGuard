"""Render API metadata without connecting to Auth or a database."""

import argparse
import json
from pathlib import Path

import sqlalchemy as sa

from backend.app.ledgerflow import _routes
from backend.app.modules.identity.access import TokenVerifier


def export(check: bool) -> None:
    schema = _routes(
        sa.create_engine("sqlite://"), TokenVerifier("https://fixture.invalid/auth/v1"), None
    ).openapi()
    snapshot = Path("docs/ledgerflow.openapi.json")
    content = json.dumps(schema, sort_keys=True, indent=2) + "\n"
    if check:
        if snapshot.read_text(encoding="utf-8") != content:
            raise SystemExit(
                "Review the API changes and regenerate the LedgerFlow snapshot and types"
            )
    else:
        snapshot.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    export(parser.parse_args().check)
