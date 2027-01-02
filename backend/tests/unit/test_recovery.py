"""Dispatcher handling of temporary source failures."""

import json
from typing import Any
from uuid import uuid4

import httpx
import pytest

from backend.app.workers.dispatcher import retry_seconds, run_once


@pytest.mark.parametrize(
    "status,code", [(408, "TRANSIENT"), (429, "TRANSIENT"), (503, "TRANSIENT"), (409, "SOURCE")]
)
def test_source_failure(status: int, code: str) -> None:
    reported: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/claim"):
            return httpx.Response(
                200,
                json={
                    "lease_id": str(uuid4()),
                    "job_id": str(uuid4()),
                    "attempt": 1,
                    "digest": "0" * 64,
                },
            )
        if request.url.path.endswith("/source"):
            return httpx.Response(status, headers={"Retry-After": "120"})
        assert request.url.path.endswith("/fail")
        reported.append(json.loads(request.content))
        return httpx.Response(204)

    with httpx.Client(
        base_url="https://test.invalid", transport=httpx.MockTransport(handle)
    ) as client:
        assert run_once(client)
    assert len(reported) == 1
    assert reported[0]["reason"] == code
    assert reported[0]["retry_after"] == (120 if status != 409 else 0)


def test_retry_date(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.app.workers.dispatcher.time", lambda: 0.5)
    assert retry_seconds("Thu, 01 Jan 1970 00:01:00 GMT") == 60
    assert retry_seconds("invalid") == 0
    assert retry_seconds(None) == 0
