"""Explicit opt-in Docker Desktop rehearsal. Run from the repository root with pytest."""

import asyncio
import hashlib
import json
import math
import os
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import sqlalchemy as sa


def serve() -> None:
    """Isolated API process with test-only response barriers and synthetic JWT issuer."""
    import uvicorn
    from fastapi import Request, Response

    from backend.app.ledgerflow import create_app, runtime_engine
    from backend.app.modules.documents.storage import Filesystem
    from backend.app.modules.identity.access import TokenVerifier
    from backend.app.schemas.worker import WorkerConfig

    config = json.load(sys.stdin)
    root = Path(config["root"])
    # A Windows virtual environment can launch a redirector with its own small working set.
    (root / "api-pid").write_text(str(os.getpid()))
    verifier = TokenVerifier("https://fixture.invalid/auth/v1")
    verifier.jwks.fetch_data = lambda: {"keys": [config["public"]]}
    engine = runtime_engine(sa.make_url(config["url"]))
    app = create_app(
        engine, verifier, Filesystem(root), WorkerConfig.model_validate(config["pair"])
    )

    @app.middleware("http")
    async def observe(request: Request, call_next: Callable[..., Any]) -> Response:
        if (root / "offline").exists():
            (root / "unavailable").touch()
            return Response(status_code=503)
        response = await call_next(request)
        if request.url.path.startswith("/internal/worker/"):
            action = request.url.path.rsplit("/", 1)[1]
            with (root / "calls").open("a") as log:
                print(action, response.status_code, file=log)
            barrier = root / ("pause-" + action)
            if barrier.exists() and response.status_code < 300:
                (root / ("paused-" + action)).touch()
                while barrier.exists():
                    await asyncio.sleep(0.05)
        return response

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        (root / "port").write_text(str(sock.getsockname()[1]))
        uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning")).run(
            sockets=[sock]
        )


def wait_for(check: Callable[[], bool], seconds: int = 60) -> None:
    until = time.monotonic() + seconds
    while not check():
        if time.monotonic() > until:
            raise TimeoutError(f"Condition timed out at line {check.__code__.co_firstlineno}")
        time.sleep(0.1)


def stats(values: list[float]) -> dict[str, float]:
    assert values
    ordered = sorted(values)
    return {f"p{p}": round(ordered[math.ceil(len(values) * p / 100) - 1], 3) for p in (50, 95)}


def test_phase4(runtime: sa.Engine, fresh_database: sa.Engine, tmp_path: Path) -> None:
    import jwt
    import pymupdf
    from test_tenant_authorization import ALICE, ATLAS, BOB, PAIRING, PRIVATE, A, headers

    from backend.app.modules.documents.storage import Filesystem

    assert runtime.url.host in ("127.0.0.1", "localhost", "::1")
    assert runtime.url.database and runtime.url.database.startswith("lf_test_")
    pdf = Path("data/samples/ledgerflow/atlas-INV-49.pdf").read_bytes()
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        scan = doc[0].get_pixmap(dpi=144).tobytes("png")
    pair = PAIRING.model_dump(mode="json") | {"token": PAIRING.token.get_secret_value()}
    pairing = tmp_path / "pair.json"
    pairing.write_text(json.dumps(pair))
    public = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(PRIVATE.public_key()))
    config = {
        "root": str(tmp_path),
        "url": runtime.url.render_as_string(hide_password=False),
        "pair": pair,
        "public": public | {"kid": "fixture", "alg": "ES256"},
    }
    project = "lf-rehearsal-" + uuid4().hex[:12]
    env = {k: v for k, v in os.environ.items() if not k.startswith("LEDGERFLOW_")}
    env["LEDGERFLOW_PAIRING_FILE"] = str(pairing.resolve())

    def compose(*args: str) -> None:
        subprocess.run(
            ["docker", "compose", "-p", project, "-f", "compose.worker.yaml", *args],
            env=env,
            check=True,
            timeout=55,
        )

    started = time.monotonic()
    server = subprocess.Popen(
        [sys.executable, "-m", "backend.tests.integration.phase4_rehearsal"],
        stdin=subprocess.PIPE,
        env=env,
    )
    report: dict[str, Any] = {"pdf_bytes": len(pdf), "scan_bytes": len(scan)}
    try:
        assert server.stdin
        server.stdin.write(json.dumps(config).encode())
        server.stdin.close()
        port_file = tmp_path / "port"
        wait_for(lambda: port_file.exists() and port_file.read_text().isdigit(), 20)
        port = int(port_file.read_text())
        env["LEDGERFLOW_API_URL"] = f"http://host.docker.internal:{port}"

        def ready() -> bool:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                    return True
            except OSError:
                return False

        wait_for(ready, 20)
        with (
            httpx.Client(
                base_url=f"http://127.0.0.1:{port}" + A + "/", trust_env=False, timeout=60
            ) as api,
            fresh_database.connect() as db,
        ):
            db = db.execution_options(isolation_level="AUTOCOMMIT")

            def scalar(sql: str) -> Any:
                return db.scalar(sa.text(sql))

            def status() -> float:
                return (
                    api.get("processing/status", headers=headers(ALICE))
                    .raise_for_status()
                    .elapsed.total_seconds()
                )

            report["first_status_s"] = status()
            report["api_launch_through_status_s"] = round(time.monotonic() - started, 3)

            def reserve(kind: str) -> httpx.Response:
                data = pdf if kind == "pdf" else scan
                return api.post(
                    "documents",
                    headers=headers(ALICE),
                    json={
                        "name": "synthetic." + kind,
                        "mime": "application/pdf" if kind == "pdf" else "image/png",
                        "size": len(data),
                        "digest": hashlib.sha256(data).hexdigest(),
                    },
                )

            def upload(kind: str) -> tuple[str, float, float]:
                start = time.monotonic()
                doc = reserve(kind).raise_for_status().json()["id"]
                Filesystem(tmp_path).put(f"{ATLAS}/{doc}", pdf if kind == "pdf" else scan)
                response = api.post(
                    f"documents/{doc}/finalize", headers=headers(ALICE)
                ).raise_for_status()
                return response.json()["job_id"], start, response.elapsed.total_seconds()

            def done(n: int) -> bool:
                return scalar("SELECT count(*) FROM ledgerflow.job_results") == n

            def launch() -> None:
                compose("up", "-d", "--force-recreate", "--no-build", "--pull", "never")

            calls = tmp_path / "calls"
            # Crash after the claim commits and before the worker sees its lease.
            job = upload("pdf")[0]
            assert api.get("jobs/" + job, headers=headers(BOB)).status_code == 404
            (tmp_path / "pause-claim").touch()
            launch()
            wait_for((tmp_path / "paused-claim").exists)
            compose("stop", "-t", "0", "worker")
            (tmp_path / "pause-claim").unlink()
            assert scalar("SELECT status FROM ledgerflow.jobs") == "claimed"
            assert done(0)
            (tmp_path / "offline").touch()
            assert api.get("processing/status", headers=headers(ALICE)).status_code == 503
            (tmp_path / "unavailable").unlink()
            # Accelerate only the disposable clock and sweep directly while dispatch is stopped.
            db.execute(
                sa.text("""UPDATE ledgerflow.job_attempts SET created_at=now()-interval '3 minutes',
                        lease_expires_at=now()-interval '1 minute' WHERE finished_at IS NULL""")
            )

            def sweep() -> None:
                with runtime.begin() as conn:
                    assert (
                        conn.scalar(sa.text("SELECT ledgerflow.recover_jobs(:org)"), {"org": ATLAS})
                        == 1
                    )

            sweep()
            assert scalar("SELECT status FROM ledgerflow.jobs") == "retry_wait"
            db.execute(
                sa.text("UPDATE ledgerflow.jobs SET ready_at=now() WHERE status='retry_wait'")
            )
            sweep()
            (tmp_path / "pause-complete").touch()
            compose("start", "worker")
            wait_for((tmp_path / "unavailable").exists)
            (tmp_path / "offline").unlink()
            wait_for((tmp_path / "paused-complete").exists)
            compose("stop", "-t", "0", "worker")
            (tmp_path / "pause-complete").unlink()
            assert done(1) and scalar("SELECT attempt_count FROM ledgerflow.jobs") == 2
            assert api.get("jobs/" + job + "/events", headers=headers(BOB)).status_code == 404
            print("Crash drills passed", flush=True)
            # One new container per cold input. The following batches keep the dispatcher alive.
            count = 1
            for label, kinds in [
                ("cold_pdf", ["pdf"]),
                ("cold_scan", ["png"]),
                ("warm_5", ["pdf"] * 4 + ["png"]),
                ("warm_10", ["pdf", "png"] * 5),
            ]:
                cold = label.startswith("cold")
                if cold and count > 1:
                    compose("stop", "worker")
                with ThreadPoolExecutor(max_workers=len(kinds)) as pool:
                    uploads = list(pool.map(upload, kinds))
                count += len(kinds)
                metrics: dict[str, Any] = {"finalize_s": stats([u[2] for u in uploads])}
                if cold:
                    before = calls.read_text().count("heartbeat 204")
                    start = time.monotonic()
                    launch()
                    wait_for(lambda: calls.read_text().count("heartbeat 204") > before)
                    metrics["launch_to_heartbeat_s"] = round(time.monotonic() - start, 3)
                completed: dict[str, float] = {}

                def observe() -> bool:
                    for ident in db.scalars(sa.text("SELECT job_id FROM ledgerflow.job_results")):
                        completed.setdefault(str(ident), time.monotonic())
                    return len(completed) == count

                wait_for(observe, 300)
                metrics["upload_to_saved_s"] = stats([completed[j] - t for j, t, _ in uploads])
                metrics["docs_per_min"] = round(
                    60 * len(kinds) / (max(completed.values()) - min(t for _, t, _ in uploads)), 2
                )
                rows = db.execute(
                    sa.text("""SELECT j.id,d.mime,extract(epoch FROM a.created_at-j.created_at),
                    extract(epoch FROM a.finished_at-a.created_at),pg_column_size(r.extraction)+pg_column_size(r.previews),
                    r.extraction::text LIKE '%"ocr"%' FROM ledgerflow.jobs j JOIN ledgerflow.documents d ON d.id=j.document_id
                    JOIN ledgerflow.job_attempts a ON a.job_id=j.id JOIN ledgerflow.job_results r ON r.job_id=j.id AND r.attempt=a.attempt
                    WHERE j.attempt_count=1""")
                ).all()
                current = [
                    row
                    for row in rows
                    if str(row[0]) in completed and str(row[0]) in {u[0] for u in uploads}
                ]
                assert len(current) == len(kinds)
                metrics["queue_s"] = stats([float(r[2]) for r in current])
                for mime in {r[1] for r in current}:
                    subset = [r for r in current if r[1] == mime]
                    if mime == "image/png":
                        assert all(r[5] for r in subset)
                    metrics[mime] = {
                        "attempt_s": stats([float(r[3]) for r in subset]),
                        "result_bytes": max(r[4] for r in subset),
                    }
                report[label] = metrics
                print(label, metrics, flush=True)
            assert count == 18
            for _ in range(2):
                assert reserve("pdf").status_code == 201
            rejected = reserve("pdf")
            assert rejected.status_code == 429 and rejected.json()["error"]["code"] == "QUOTA"
            assert scalar("SELECT count(*) FROM ledgerflow.jobs WHERE status='complete'") == 18
            assert scalar("SELECT count(DISTINCT job_id) FROM ledgerflow.job_results") == 18
            assert scalar("SELECT count(*) FROM ledgerflow.job_attempts") == 19
            assert done(18)
            report["status_30_s"] = stats([status() for _ in range(30)])
            api_pid = int((tmp_path / "api-pid").read_text())
            if sys.platform == "win32":
                report["api_peak_bytes"] = int(
                    subprocess.check_output(
                        [
                            "powershell.exe",
                            "-NoProfile",
                            "-Command",
                            f"(Get-Process -Id {api_pid} -ErrorAction Stop).PeakWorkingSet64",
                        ]
                    )
                )
            elif sys.platform == "linux":
                report["api_peak_bytes"] = (
                    int(Path(f"/proc/{api_pid}/status").read_text().split("VmHWM:")[1].split()[0])
                    * 1024
                )
            before = len(calls.read_text().splitlines())
            time.sleep(31)
            report["idle_31s"] = calls.read_text().splitlines()[before:]
            assert done(18)
            print("PHASE4", json.dumps(report), flush=True)
    finally:
        server.terminate()
        server.wait(timeout=10)
        try:
            compose("down")
        finally:
            pairing.unlink(missing_ok=True)


if __name__ == "__main__":
    serve()
else:
    from test_tenant_authorization import runtime as runtime
