"""An owned stdlib worker; its private pipe controls one native container."""

import argparse
import os
from pathlib import Path
import shutil
import threading

from .analysis import analyze
from .artifacts import bundle, load, seal
from .contract import ROOT, decode, method, sha, write_json
from .native import Cancelled, execute, provider
from .source import Catalog

LOADED = method()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--owned-parent", action="store_true")
    args = parser.parse_args()
    directory = args.directory.resolve()
    stop = threading.Event()

    def owner():
        try:
            while os.read(0, 4096):
                pass
        finally:
            stop.set()

    if args.owned_parent:
        threading.Thread(target=owner, daemon=True).start()
    write_json(
        directory / "worker-identity.json", {"pid": os.getpid(), "parent": os.getppid()}
    )
    request = decode((directory / "admitted.json").read_bytes())
    try:
        if (
            request["method"] != LOADED
            or method() != LOADED
            or provider() != request["provider"]
        ):
            raise ValueError("Loaded worker/runtime differs from admitted identity")
        catalog = Catalog()
        if catalog.source_id != request["source_id"]:
            raise ValueError("Source differs from admission")
        inputs = directory / "input"
        inputs.mkdir(exist_ok=False)
        catalog.materialize(inputs)
        for name in ("guardian.sh", "common.sh", "capture.sh", "restore.sh"):
            raw = (ROOT / "native" / name).read_bytes()
            if sha(raw) != LOADED["files"]["native/" + name]:
                raise ValueError(
                    "Native script changed during snapshot materialization"
                )
            (inputs / name).write_bytes(raw)
        if request["specification"]["kind"] == "restore":
            if args.capture is None:
                raise ValueError("Restore requires its immutable accepted capture")
            report, _, snapshots = load(
                args.capture, expected_manifest=request["capture"]["manifest_sha256"]
            )
            if (
                report["request"]["method"] != LOADED
                or report["request"]["source_id"] != request["source_id"]
                or report["request"]["id"] != request["specification"]["capture_id"]
            ):
                raise ValueError("Capture lineage differs from admitted restore")
            bundle(snapshots["base-and-wal.tar.gz"], snapshots["backup_manifest.json"])
            (inputs / "base-and-wal.tar.gz").write_bytes(
                snapshots["base-and-wal.tar.gz"]
            )
        native = execute(directory, request, stop)
        if stop.is_set():
            raise Cancelled("Cancelled before report construction")
        output = directory / "output"
        report = analyze(output, request, catalog, native)
        catalog.unchanged()
        if method() != LOADED or provider() != request["provider"]:
            raise ValueError("Implementation/runtime changed before publication")
        shutil.copyfile(
            directory / "native-cleanup.json", output / "native-cleanup.json"
        )
        if stop.is_set():
            raise Cancelled("Cancelled before artifact sealing")
        digest = seal(output, request, report)
        write_json(
            directory / "worker-result.json", {"ok": True, "manifest_sha256": digest}
        )
    except Exception as error:
        write_json(
            directory / "worker-result.json",
            {
                "ok": False,
                "cancelled": isinstance(error, Cancelled),
                "error": f"{type(error).__name__}: {error}"[:500],
            },
        )
    finally:
        write_json(
            directory / "worker-exit.json",
            {"pid": os.getpid(), "stop_requested": stop.is_set()},
        )


if __name__ == "__main__":
    main()
