"""One isolated request via stdin. Reserve stdout for the result alone."""

import base64
import contextlib
import sys
from pathlib import Path


def main() -> None:
    # -I ignores PYTHONPATH and the working directory. Trust only this source tree.
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from backend.app.workers.runner import preview, process

    mime, target = sys.argv[1:]
    data = sys.stdin.buffer.read(10_000_001)
    if target == "bundle":
        from backend.app.modules.documents.validate import valid
        from backend.app.schemas.worker import MAX_BODY, Artifact

        if not valid(data, mime):
            raise ValueError("Invalid source")
        with contextlib.redirect_stdout(sys.stderr):
            extraction = process(data, mime)
            pages = []
            total = 0
            for index in range(extraction.pages):
                encoded = base64.b64encode(preview(data, mime, index)).decode("ascii")
                total += len(encoded)
                if total > MAX_BODY:
                    raise ValueError("Preview size limit")
                pages.append(encoded)
            result = Artifact(extraction=extraction, previews=pages).model_dump_json().encode()
    elif target == "extract":
        with contextlib.redirect_stdout(sys.stderr):
            result = process(data, mime).model_dump_json().encode()
    else:
        result = preview(data, mime, int(target))
    sys.stdout.buffer.write(result)


if __name__ == "__main__":
    try:
        main()
    except ImportError:
        sys.exit(2)
