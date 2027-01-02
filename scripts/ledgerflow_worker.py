"""Create a per-workspace pairing file without printing worker credentials."""

import argparse
import json
import secrets
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID, uuid4


def pair_workspace(choices: Sequence[tuple[UUID, str]]) -> None:
    for index, (ident, name) in enumerate(choices, 1):
        print(index, ascii(name), ident)
    raw = input("Choose the fictional workspace number for this worker (blank to skip): ").strip()
    if not raw:
        return
    if not raw.isdecimal() or not 1 <= int(raw) <= len(choices):
        raise SystemExit("No workspace selected. The database upgrade is already complete.")
    configure(choices[int(raw) - 1][0])


def configure(org: UUID) -> None:
    path = Path(".venv/ledgerflow-worker.json")
    path.parent.mkdir(exist_ok=True)
    if path.exists():
        raise SystemExit(
            "Worker already configured. Stop the worker and API before rotating the pairing file."
        )
    path.touch(mode=0o600, exist_ok=False)
    path.write_text(
        json.dumps(
            {
                "organization_id": str(org),
                "worker_id": str(uuid4()),
                "token": secrets.token_urlsafe(48),
            }
        ),
        encoding="utf8",
    )
    print("Worker paired with workspace", org)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=UUID)
    configure(parser.parse_args().workspace)
