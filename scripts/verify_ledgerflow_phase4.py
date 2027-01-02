"""Run the synthetic Phase 4 rehearsal with a disposable loopback-only PostgreSQL."""

import os
import secrets
import subprocess
import sys
import time
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    env = {k: v for k, v in os.environ.items() if not k.startswith("LEDGERFLOW_")}
    password = secrets.token_hex(24)
    container = "lf-verify-" + secrets.token_hex(8)
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "--name",
            container,
            "-e",
            "POSTGRES_USER=lf_admin",
            "-e",
            "POSTGRES_PASSWORD",
            "-p",
            "127.0.0.1::5432",
            "pgvector/pgvector:pg17",
        ],
        env=env | {"POSTGRES_PASSWORD": password},
        check=True,
    )
    try:
        for _ in range(30):
            if (
                subprocess.run(
                    [
                        "docker",
                        "exec",
                        container,
                        "pg_isready",
                        "-q",
                        "-h",
                        "127.0.0.1",
                        "-U",
                        "lf_admin",
                        "-d",
                        "postgres",
                    ]
                ).returncode
                == 0
            ):
                break
            time.sleep(1)
        else:
            raise TimeoutError("Local test database did not start")
        address = subprocess.check_output(["docker", "port", container, "5432/tcp"], text=True)
        host, port = address.strip().split(":")
        if host != "127.0.0.1" or not port.isdigit():
            raise RuntimeError("Unexpected database binding")
        env["LEDGERFLOW_TEST_ADMIN_URL"] = (
            f"postgresql://lf_admin:{password}@{host}:{port}/postgres"
        )
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-s",
                "--tb=short",
                "backend/tests/integration/phase4_rehearsal.py",
            ],
            cwd=root,
            env=env,
        ).returncode
    finally:
        subprocess.run(["docker", "stop", container], check=True)


if __name__ == "__main__":
    raise SystemExit(main())
