from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest
from fastapi import HTTPException

from backend.app.modules.review.processing import LocalProcessor

PDF = Path(__file__).resolve().parents[3] / "data/samples/ledgerflow/atlas-INV-49.pdf"


def test_local_transport() -> None:
    processor = LocalProcessor()
    data = PDF.read_bytes()
    result = processor.extract(data, "application/pdf")
    assert set(result) == {"pages", "fields", "line_count"}
    assert result["fields"]["po_number"]["value"] == "PO-101"
    assert processor.preview(data, "application/pdf", 0).startswith(b"\x89PNG")
    with pytest.raises(HTTPException) as invalid:
        processor.extract(b"invalid", "application/pdf")
    assert invalid.value.status_code == 422


def test_unavailable_interpreter(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("LEDGERFLOW_WORKER_PYTHON", str(tmp_path / "unavailable"))
    with pytest.raises(HTTPException) as unavailable:
        LocalProcessor().extract(b"private", "application/pdf")
    assert unavailable.value.status_code == 503
    assert unavailable.value.detail["code"] == "PROCESSOR_UNAVAILABLE"


@pytest.mark.parametrize(
    "output",
    [
        b"private",
        b'{"version":"extraction.v2","fields":{},"pages":1,"line_count":1}',
        b'{"version":"extraction.v1","fields":{"x":{"value":"x","source":"pdf","conf":1,"bbox":[0,0,2,1],"page":0}},"pages":1,"line_count":1}',
        b'{"version":"extraction.v1","fields":{"x":{"value":"x","source":"pdf","conf":1,"bbox":[0,0,1,1],"page":1}},"pages":1,"line_count":1}',
    ],
)
def test_invalid_worker_response(monkeypatch: pytest.MonkeyPatch, output: bytes) -> None:
    def run(args: list[str], **kwargs: Any) -> CompletedProcess[bytes]:
        assert "-I" in args and "private" not in args
        assert "LEDGERFLOW_RUNTIME_URL" not in kwargs["env"]
        return CompletedProcess(args, 0, stdout=output)

    monkeypatch.setenv("LEDGERFLOW_RUNTIME_URL", "private")
    monkeypatch.setattr("subprocess.run", run)
    with pytest.raises(HTTPException) as invalid:
        LocalProcessor().extract(b"private", "application/pdf")
    assert invalid.value.status_code == 502
    assert "private" not in str(invalid.value.detail)


def test_local_pairing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from uuid import uuid4

    from backend.app.schemas.worker import WorkerConfig
    from scripts.ledgerflow_worker import pair_workspace

    monkeypatch.chdir(tmp_path)
    first, second = uuid4(), uuid4()
    choices = [(first, "Atlas"), (second, "Birch")]
    monkeypatch.setattr("builtins.input", lambda _: "2")
    pair_workspace(choices)
    path = tmp_path / ".venv" / "ledgerflow-worker.json"
    config = WorkerConfig.model_validate_json(path.read_bytes())
    assert config.organization_id == second
    assert config.token.get_secret_value() not in capsys.readouterr().out
    with pytest.raises(SystemExit):
        pair_workspace(choices)
    assert WorkerConfig.model_validate_json(path.read_bytes()) == config
