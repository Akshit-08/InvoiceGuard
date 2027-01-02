"""Temporary synchronous transport until the PostgreSQL dispatcher is in service."""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Protocol

from pydantic import ValidationError

from backend.app.modules.identity.authorization import failure
from backend.app.schemas.processing import ExtractionV1


class Processor(Protocol):
    def extract(self, data: bytes, mime: str) -> dict[str, Any]: ...

    def preview(self, data: bytes, mime: str, page: int) -> bytes: ...


class LocalProcessor:
    def __init__(self, python: str | None = None) -> None:
        self.python = python or os.environ.get("LEDGERFLOW_WORKER_PYTHON") or sys.executable

    def _run(self, data: bytes, mime: str, target: str) -> bytes:
        script = Path(__file__).resolve().parents[2] / "workers" / "local.py"
        try:
            result = subprocess.run(
                [self.python, "-I", str(script), mime, target],
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=70,
                env={
                    k: os.environ[k]
                    for k in ("SystemRoot", "WINDIR", "TEMP", "TMP", "PATH")
                    if k in os.environ
                },
            )
        except (subprocess.SubprocessError, OSError):
            raise failure(
                503, "PROCESSOR_UNAVAILABLE", "Processing unavailable. Retry later."
            ) from None
        if result.returncode == 2:
            raise failure(503, "PROCESSOR_UNAVAILABLE", "Processing unavailable. Retry later.")
        if result.returncode:
            raise failure(422, "DECODER", "Unable to read this file. Try a simpler export.")
        return result.stdout

    def extract(self, data: bytes, mime: str) -> dict[str, Any]:
        try:
            result = ExtractionV1.model_validate_json(self._run(data, mime, "extract"))
        except ValidationError:
            raise failure(502, "PROCESSOR_RESULT", "Invalid extraction result.") from None
        return result.model_dump(exclude={"version"})

    def preview(self, data: bytes, mime: str, page: int) -> bytes:
        image = self._run(data, mime, str(page))
        if not image.startswith(b"\x89PNG\r\n\x1a\n"):
            raise failure(502, "PROCESSOR_RESULT", "Invalid preview result.")
        return image
