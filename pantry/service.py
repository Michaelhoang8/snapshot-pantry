"""One workspace owner, serial jobs and a cancellation-fenced acceptance boundary."""

import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time

from .artifacts import load
from .contract import (
    ROOT,
    Conflict,
    decode,
    identifier,
    method,
    sha,
    specification,
    write_json,
)
from .native import provider
from .source import Catalog
from .store import Store

LOADED = method()


class Owner:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("a+b")
        try:
            self.file.seek(0, os.SEEK_END)
            if self.file.tell() == 0:
                self.file.write(b"0")
                self.file.flush()
            self.file.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            self.file.close()
            raise Conflict("Another process owns this workspace") from None

    def close(self):
        self.file.close()


class Service:
    def __init__(self, directory, start=True):
        self.directory = Path(directory).resolve()
        self.owner = Owner(self.directory / "owner.lock")
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.active = None
        self.last_worker_error = None
        try:
            self.catalog = Catalog()
            self.store = Store(self.directory / "ledger.sqlite")
            self.staging, self.accepted = (
                self.directory / "staging",
                self.directory / "accepted",
            )
            self.staging.mkdir(exist_ok=True)
            self.accepted.mkdir(exist_ok=True)
            for row in self.store.listing():
                if row["state"] in ("running", "cancelling"):
                    if not self.reconcile(row):
                        self.store.finish(
                            row["id"],
                            row["token"],
                            "interrupted",
                            error="Previous owner ended before verified artifact acceptance",
                        )
            self.thread = threading.Thread(target=self.work, daemon=True)
            if start:
                self.thread.start()
        except BaseException:
            self.owner.close()
            raise

    def ensure_current(self):
        if self.stop.is_set() or method() != LOADED:
            raise Conflict(
                "Service is closing or implementation changed; restart before admission"
            )
        self.catalog.unchanged()

    def submit(self, key, value):
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key):
            raise ValueError(
                "Request key must use 1–64 ASCII letters, digits, underscores or hyphens"
            )
        spec = specification(value)
        with self.lock:
            self.ensure_current()
            payload = {
                "specification": spec,
                "source_id": self.catalog.source_id,
                "method": LOADED,
                "provider": provider(),
            }
            if spec["kind"] == "restore":
                parent = self.store.get(spec["capture_id"])
                if (
                    parent["state"] != "completed"
                    or parent["payload"]["specification"]["kind"] != "capture"
                ):
                    raise Conflict("Select a completed verified capture")
                report, _, _ = load(
                    self.accepted / parent["id"],
                    parent["request"],
                    parent["manifest_sha"],
                )
                if (
                    report["request"]["method"] != LOADED
                    or report["request"]["source_id"] != self.catalog.source_id
                ):
                    raise Conflict(
                        "Capture belongs to a different implementation/source snapshot"
                    )
                payload["capture"] = {
                    "manifest_sha256": parent["manifest_sha"],
                    "target": next(
                        point
                        for point in report["points"]
                        if point["name"] == spec["target"]
                    ),
                    "delete_count": report["request"]["specification"]["delete_count"],
                    "system_identifier": report["primary"]["system_identifier"],
                    "transactions": report["transactions"],
                }
            return self.store.submit(key, payload)

    def reconcile(self, row):
        directory = self.accepted / row["id"]
        if not directory.exists():
            return False
        report, _, snapshots = load(directory, row["request"])
        if report["outcome"] not in (
            "captured",
            "restored",
            "backup-rejected",
            "recovery-rejected",
        ):
            raise ValueError("Accepted report has an invalid native outcome")
        state = "rejected" if report["outcome"].endswith("rejected") else "completed"
        self.store.finish(
            row["id"],
            row["token"],
            state,
            sha(snapshots["manifest.json"]),
            recovered=True,
        )
        return True

    def cancel(self, ident, revision):
        identifier(ident)
        if type(revision) is not int or not 1 <= revision <= 100:
            raise ValueError("Revision must be a positive integer")
        with self.lock:
            row = self.store.get(ident)
            if row["state"] in ("running", "cancelling") and self.reconcile(row):
                raise Conflict("The verified result was already accepted")
            self.store.cancel(ident, revision)
            if self.active and self.active[0] == ident:
                stream = self.active[1].stdin
                if stream and not stream.closed:
                    stream.close()

    def work(self):
        while not self.stop.wait(0.05):
            try:
                with self.lock:
                    request = self.store.claim() if not self.stop.is_set() else None
                self.last_worker_error = None
            except sqlite3.OperationalError as error:
                self.last_worker_error = str(error)[:300]
                self.stop.wait(0.25)
                continue
            if request:
                self.execute(request)

    def execute(self, request):
        process, log = None, None
        directory = self.staging / request["id"]
        try:
            directory.mkdir(exist_ok=False)
            write_json(directory / "admitted.json", request)
            log = (directory / "worker.log").open("wb")
            command = [
                getattr(sys, "_base_executable", sys.executable),
                "-m",
                "pantry.worker",
                "--directory",
                str(directory),
                "--owned-parent",
            ]
            if request["specification"]["kind"] == "restore":
                command.extend(
                    (
                        "--capture",
                        str(self.accepted / request["specification"]["capture_id"]),
                    )
                )
            with self.lock:
                row = self.store.get(request["id"])
                if self.stop.is_set() or row["state"] == "cancelling":
                    self.store.finish(
                        request["id"],
                        request["attempt"],
                        "cancelled",
                        error="Cancelled before worker launch",
                    )
                    return
                process = subprocess.Popen(
                    command,
                    cwd=ROOT,
                    stdin=subprocess.PIPE,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
                self.active = (request["id"], process)
            begun = time.monotonic()
            while process.poll() is None:
                if self.stop.wait(0.04) or time.monotonic() - begun > 150:
                    if not process.stdin.closed:
                        process.stdin.close()
                    try:
                        process.wait(timeout=25)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                    break
            with self.lock:
                row = self.store.get(request["id"])
                if self.reconcile(row):
                    return
                if row["state"] == "cancelling" or self.stop.is_set():
                    self.store.finish(
                        row["id"],
                        request["attempt"],
                        "cancelled" if row["state"] == "cancelling" else "interrupted",
                        error="Owner/cancellation ended work before acceptance",
                    )
                    return
                result = decode((directory / "worker-result.json").read_bytes())
                if process.returncode != 0 or result.get("ok") is not True:
                    self.store.finish(
                        row["id"],
                        request["attempt"],
                        "failed",
                        error=result.get(
                            "error", "Worker exited without a verified result"
                        ),
                    )
                    return
                self.ensure_current()
                report, _, _ = load(
                    directory / "output", request, result["manifest_sha256"]
                )
                state = (
                    "rejected"
                    if report["outcome"].endswith("rejected")
                    else "completed"
                )
                os.replace(directory / "output", self.accepted / row["id"])
                self.store.finish(
                    row["id"], request["attempt"], state, result["manifest_sha256"]
                )
        except Exception as error:
            with self.lock:
                row = self.store.get(request["id"])
                if row["state"] in ("running", "cancelling") and not self.reconcile(
                    row
                ):
                    self.store.finish(
                        row["id"],
                        request["attempt"],
                        "cancelled" if row["state"] == "cancelling" else "failed",
                        error=f"{type(error).__name__}: {error}",
                    )
        finally:
            if process:
                if process.stdin and not process.stdin.closed:
                    process.stdin.close()
                if process.poll() is None:
                    try:
                        process.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
            if log:
                log.close()
            with self.lock:
                self.active = None

    def report(self, ident):
        row = self.store.get(identifier(ident))
        if row["state"] not in ("completed", "rejected") or not row["manifest_sha"]:
            raise Conflict("No verified accepted result is available")
        return load(self.accepted / ident, row["request"], row["manifest_sha"])

    def snapshot(self, ident):
        row = self.store.get(identifier(ident))
        row["progress"] = []
        progress = self.staging / ident / "output/progress.jsonl"
        if row["state"] in ("running", "cancelling") and progress.exists():
            raw = progress.read_bytes()[:16_384]
            row["progress"] = [
                decode(line) for line in raw.splitlines() if line.endswith(b"}")
            ][:32]
        if row["state"] in ("completed", "rejected"):
            row["report"] = self.report(ident)[0]
        return row

    def close(self):
        with self.lock:
            self.stop.set()
            if self.active and self.active[1].stdin and not self.active[1].stdin.closed:
                self.active[1].stdin.close()
        if self.thread.is_alive():
            self.thread.join(timeout=35)
        if self.thread.is_alive():
            raise RuntimeError("Owned worker has not ended; workspace lock retained")
        self.owner.close()
