"""Actual native cleanup/restart drills in a fresh, explicitly owned workspace."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pantry.contract import method, now, write_json  # noqa: E402
from pantry.native import control  # noqa: E402
from pantry.service import Service  # noqa: E402


def until(check, timeout=25, description="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.04)
    raise TimeoutError("Timed out waiting for " + description)


def running_stage(workspace, ident):
    stage = workspace / "staging" / ident
    progress, process = stage / "output/progress.jsonl", stage / "process.json"
    if not progress.exists() or not process.exists():
        return None
    phases = progress.read_text().splitlines()
    if not any('"phase":"importing"' in line for line in phases):
        return None
    observed = json.loads(process.read_bytes())
    inspected = control(["inspect", observed["container"]], check=False)
    if inspected.returncode:
        return None
    native = json.loads(inspected.stdout)[0]
    if (
        not native["State"]["Running"]
        or native["Config"]["Labels"].get("app.snapshot-pantry.owner")
        != observed["token"]
    ):
        return None
    return {
        "stage": str(stage),
        "process": observed,
        "container_state": native["State"],
        "phases": phases,
    }


def absent(name):
    result = control(["inspect", name], check=False)
    return result.returncode != 0 and b"no such" in result.stderr.lower()


def process_ended(pid):
    """Read-only liveness observation; never signal a PID obtained from a file."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x00100000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 87  # Invalid PID, not access denied.
        try:
            return kernel.WaitForSingleObject(handle, 0) == 0
        finally:
            kernel.CloseHandle(handle)
    path = Path("/proc") / str(pid) / "stat"
    try:
        # A reparented zombie is no longer running; its OS parent owns reaping.
        return path.read_text().rsplit(")", 1)[1].split()[0] == "Z"
    except FileNotFoundError:
        return True


def terminal(service, ident):
    row = service.store.get(ident)
    return row if row["state"] not in ("queued", "running", "cancelling") else None


def submit(service, key):
    return service.submit(key, {"kind": "capture", "title": key, "delete_count": 20})[0]


def interrupt_case(workspace, kind):
    service = Service(workspace)
    try:
        ident = submit(service, kind)
        observed = until(
            lambda: running_stage(workspace, ident),
            description="actual PostgreSQL importing",
        )
        begun = time.monotonic()
        if kind == "user-cancel":
            row = service.store.get(ident)
            service.cancel(ident, row["revision"])
        else:
            with service.lock:
                active_id, worker = service.active
                if active_id != ident:
                    raise AssertionError("Owned worker changed before kill")
                recorded = json.loads(
                    (
                        workspace / "staging" / ident / "worker-identity.json"
                    ).read_bytes()
                )
                if recorded["pid"] != worker.pid:
                    raise AssertionError(
                        "Popen handle does not own the recorded analytical worker"
                    )
                worker.kill()
        row = until(
            lambda: terminal(service, ident),
            description="terminal cancellation/failure",
        )
        until(
            lambda: absent(observed["process"]["container"]),
            description="owned container removal",
        )
        until(
            lambda: process_ended(observed["process"]["pid"]),
            description="Docker CLI exit",
        )
        if row["state"] != ("cancelled" if kind == "user-cancel" else "failed"):
            raise AssertionError(row)
        if (service.accepted / ident).exists() or row["manifest_sha"]:
            raise AssertionError("Interrupted native work was accepted")
        result = {
            "case": kind,
            "job": row,
            "observed": observed,
            "seconds_to_terminal_and_absence": time.monotonic() - begun,
            "accepted": False,
            "container_absent": True,
            "docker_cli_ended": True,
        }
        if kind == "user-cancel":
            following = submit(service, "successful-work-after-cancel")
            next_row = until(
                lambda: terminal(service, following),
                timeout=150,
                description="subsequent successful capture",
            )
            if next_row["state"] != "completed":
                raise AssertionError(next_row)
            result["following_capture"] = {
                "id": following,
                "manifest_sha256": next_row["manifest_sha"],
                "state": next_row["state"],
            }
        return result
    finally:
        service.close()


def owner_child(workspace):
    service = Service(workspace)
    try:
        ident = submit(service, "hard-owner-loss")
        write_json(workspace / "owner-ready.json", {"id": ident, "pid": os.getpid()})
        while True:
            time.sleep(0.1)
    finally:
        service.close()


def owner_loss(workspace):
    workspace.mkdir(parents=True)
    with (workspace / "owner.log").open("wb") as log:
        owner = subprocess.Popen(
            [
                getattr(sys, "_base_executable", sys.executable),
                str(Path(__file__).resolve()),
                "--owner-child",
                "--workspace",
                str(workspace),
            ],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            ready_path = workspace / "owner-ready.json"
            until(ready_path.exists, description="owner process admission")
            ready = json.loads(ready_path.read_bytes())
            if ready["pid"] != owner.pid:
                raise AssertionError("Wrong owner process handle")
            observed = until(
                lambda: running_stage(workspace, ready["id"]),
                description="actual PostgreSQL before owner kill",
            )
            stage = workspace / "staging" / ready["id"]
            worker = json.loads((stage / "worker-identity.json").read_bytes())
            begun = time.monotonic()
            owner.kill()
            owner.wait(timeout=5)
            until(
                lambda: absent(observed["process"]["container"]),
                description="container cleanup after owner EOF",
            )
            until(
                lambda: (stage / "worker-exit.json").exists(),
                description="owned worker exit receipt",
            )
            until(
                lambda: process_ended(worker["pid"]),
                description="analytical worker exit",
            )
            until(
                lambda: process_ended(observed["process"]["pid"]),
                description="orphaned Docker CLI exit",
            )
            elapsed = time.monotonic() - begun
            recovered = Service(workspace, start=False)
            try:
                row = recovered.store.get(ready["id"])
                if (
                    row["state"] != "interrupted"
                    or row["manifest_sha"]
                    or (recovered.accepted / row["id"]).exists()
                ):
                    raise AssertionError(row)
            finally:
                recovered.close()
            return {
                "case": "hard-owner-loss",
                "owner_pid": owner.pid,
                "worker": worker,
                "observed": observed,
                "job_after_restart": row,
                "seconds_to_container_absence_and_worker_exit": elapsed,
                "accepted": False,
                "container_absent": True,
                "worker_ended": True,
                "docker_cli_ended": True,
            }
        finally:
            if owner.poll() is None:
                owner.kill()
                owner.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--owner-child", action="store_true")
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    if args.owner_child:
        return owner_child(workspace)
    if workspace.exists():
        raise SystemExit(
            "Choose a new qualification workspace; existing evidence is never deleted"
        )
    workspace.mkdir(parents=True)
    results = []
    for kind in ("user-cancel", "hard-worker-loss"):
        results.append(interrupt_case(workspace / kind, kind))
        write_json(
            workspace / "qualification.json", {"method": method(), "cases": results}
        )
        print(kind + " passed", flush=True)
    results.append(owner_loss(workspace / "hard-owner-loss"))
    write_json(
        workspace / "qualification.json",
        {
            "schema": "pantry-lifecycle/v1",
            "recorded_at": now(),
            "method": method(),
            "cases": results,
            "scope": "Actual local PostgreSQL work was observed after startup; cancellation and process kills used owned handles. This tests process lifecycle and restart reconciliation, not host power loss or durable disk failure.",
        },
    )
    print("hard-owner-loss passed", flush=True)


if __name__ == "__main__":
    main()
