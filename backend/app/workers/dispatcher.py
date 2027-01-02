"""Outbound, single-job CPU dispatcher. No access to SQL or storage credentials."""

import hashlib
import os
import signal
import subprocess
import sys
from email.utils import parsedate_to_datetime
from math import ceil
from pathlib import Path
from threading import Event, Thread
from time import monotonic, time
from urllib.parse import urlsplit

import httpx

from backend.app.schemas.worker import MAX_BODY, Artifact, Lease, WorkerConfig

ROOT = "/internal/worker/"


def bundle(data: bytes, mime: str) -> Artifact:
    result = subprocess.run(
        [sys.executable, "-I", str(Path(__file__).with_name("local.py")), mime, "bundle"],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=85,
        check=True,
        env={
            key: os.environ[key]
            for key in (
                "SystemRoot",
                "WINDIR",
                "TEMP",
                "TMP",
                "PATH",
                "HOME",
                "OPENBLAS_NUM_THREADS",
                "OMP_NUM_THREADS",
            )
            if key in os.environ
        },
    )
    if len(result.stdout) > MAX_BODY - 1024:
        raise ValueError("Result exceeds limit")
    return Artifact.model_validate_json(result.stdout)


def retry_seconds(header: str | None) -> int:
    if not header:
        return 0
    try:
        seconds = (
            int(header)
            if header.isdigit()
            else ceil(parsedate_to_datetime(header).timestamp() - time())
        )
        return max(0, min(seconds, 2147483647))
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def run_once(client: httpx.Client) -> bool:
    claim = client.post(ROOT + "claim").raise_for_status().json()
    if claim is None:
        return False
    lease = Lease.model_validate(claim)
    args = lease.model_dump(mode="json")

    def fail(reason: str, delay: int = 0) -> bool:
        client.post(
            ROOT + "fail", json=args | {"reason": reason, "retry_after": delay}
        ).raise_for_status()
        print("Processing failed:", reason, flush=True)
        return True

    try:
        with client.stream("POST", ROOT + "source", json=args) as response:
            if response.status_code in (408, 429) or response.status_code >= 500:
                raise httpx.HTTPStatusError(
                    "Temporary source failure", request=response.request, response=response
                )
            if response.status_code != 200:
                raise ValueError
            mime = response.headers["content-type"]
            data = bytearray()
            for chunk in response.iter_bytes(65536):
                data.extend(chunk)
                if len(data) > 10_000_000:
                    raise ValueError
        if hashlib.sha256(data).hexdigest() != lease.digest:
            raise ValueError
    except httpx.HTTPStatusError as exc:
        return fail("TRANSIENT", retry_seconds(exc.response.headers.get("retry-after")))
    except httpx.HTTPError:
        return fail("TRANSIENT")
    except (KeyError, ValueError):
        return fail("SOURCE")
    client.post(ROOT + "renew", json=args).raise_for_status()
    try:
        artifact = bundle(bytes(data), mime)
    except subprocess.TimeoutExpired:
        return fail("TIMEOUT")
    except (OSError, subprocess.CalledProcessError, ValueError):
        return fail("DECODE")
    client.post(ROOT + "renew", json=args).raise_for_status()
    submitted = client.post(
        ROOT + "complete", json=args | {"result": artifact.model_dump(mode="json")}
    )
    if submitted.status_code in (413, 422):
        return fail("INVALID_RESULT")
    if submitted.status_code in (408, 429) or submitted.status_code >= 500:
        return fail("TRANSIENT", retry_seconds(submitted.headers.get("retry-after")))
    submitted.raise_for_status()
    print("Processing complete.", flush=True)
    return True


def send_heartbeat(client: httpx.Client) -> None:
    try:
        client.post(ROOT + "heartbeat", timeout=10).raise_for_status()
    except httpx.HTTPError:
        print("Worker heartbeat unavailable. Retrying next interval.", flush=True)


def recover(client: httpx.Client) -> None:
    try:
        client.post(ROOT + "recover", timeout=10).raise_for_status()
    except httpx.HTTPError:
        print("Recovery unavailable. Retrying next interval.", flush=True)


def pulse(client: httpx.Client, stop: Event) -> None:
    # Keep polling and slow OCR independent. A pulse never extends a job lease.
    delay = 30.0
    while not stop.wait(delay):
        started = monotonic()
        send_heartbeat(client)
        recover(client)
        # HTTP timeout is bounded. Keep a consistent interval between sends.
        delay = max(1.0, 30 - (monotonic() - started))


def main() -> None:
    url = os.environ.get("LEDGERFLOW_API_URL", "http://host.docker.internal:8001")
    parsed = urlsplit(url)
    if parsed.scheme != "https" and not (
        parsed.scheme == "http"
        and parsed.hostname in ("127.0.0.1", "localhost", "host.docker.internal")
    ):
        raise SystemExit("Use HTTPS for a remote API")
    config = WorkerConfig.model_validate_json(
        Path(os.environ.get("LEDGERFLOW_WORKER_CONFIG", "/run/secrets/worker")).read_bytes()
    )
    with httpx.Client(
        base_url=url,
        headers={"Authorization": "Bearer " + config.token.get_secret_value()},
        timeout=30,
        trust_env=False,
    ) as client:
        send_heartbeat(client)
        recover(client)
        if "--once" in sys.argv:
            run_once(client)
            return
        stop = Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        heartbeat = Thread(target=pulse, args=(client, stop), daemon=True)
        heartbeat.start()
        try:
            delay = 10
            while not stop.is_set():
                try:
                    if run_once(client):
                        delay = 10
                        continue
                except (httpx.HTTPError, ValueError):
                    print("Worker request unavailable. Retrying.", flush=True)
                stop.wait(delay)
                delay = min(30, delay + 5)
        finally:
            stop.set()
            heartbeat.join()


if __name__ == "__main__":
    main()
