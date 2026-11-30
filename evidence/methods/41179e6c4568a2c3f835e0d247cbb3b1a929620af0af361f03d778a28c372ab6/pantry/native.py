"""One no-network Docker container, exact labels, bounded controls and private EOF."""

import json
import os
import subprocess
import time

from .contract import IMAGE, Rejected, now, write_json


class Cancelled(Exception):
    pass


def control(arguments, timeout=8, check=True):
    result = subprocess.run(
        ["docker", *arguments],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
    )
    if check and result.returncode:
        raise RuntimeError(
            "Docker control failed: " + result.stderr.decode(errors="replace")[:500]
        )
    return result


def provider():
    result = control(["image", "inspect", IMAGE])
    item = json.loads(result.stdout)[0]
    if (
        item["Architecture"] != "amd64"
        or item["Os"] != "linux"
        or IMAGE not in item["RepoDigests"]
        and "docker.io/library/" + IMAGE not in item["RepoDigests"]
    ):
        raise Rejected("Pinned Linux amd64 PostgreSQL image is unavailable")
    return {
        "image": IMAGE,
        "image_id": item["Id"],
        "architecture": item["Architecture"],
        "os": item["Os"],
    }


def remove_owned(name, token):
    result = control(["inspect", name], check=False)
    if result.returncode:
        if b"no such" in result.stderr.lower():
            return
        raise RuntimeError(
            "Cannot confirm owned container cleanup: "
            + result.stderr.decode(errors="replace")[:300]
        )
    item = json.loads(result.stdout)[0]
    if item["Config"]["Labels"].get("app.snapshot-pantry.owner") != token:
        raise Rejected("Container ownership label differs; no removal attempted")
    control(["rm", "-f", name], timeout=10)


def execute(directory, request, stop, on_started=lambda *_: None):
    token = request["attempt"]
    name = "snapshot-pantry-" + request["id"][:12] + "-" + token[:10]
    inputs, output = directory / "input", directory / "output"
    output.mkdir(exist_ok=False)
    if os.name != "nt":
        output.chmod(
            0o777
        )  # Only this owned, public-data staging directory is shared with UID 999.
    spec = request["specification"]
    arguments = (
        [spec["kind"], str(spec["delete_count"])]
        if spec["kind"] == "capture"
        else [
            "restore",
            spec["target"],
            spec["fault"],
            request["capture"]["target"]["wal_file"],
        ]
    )
    command = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--name",
        name,
        "--label",
        "app.snapshot-pantry.owner=" + token,
        "--network",
        "none",
        "--memory",
        "768m",
        "--memory-swap",
        "768m",
        "--cpus",
        "1.5",
        "--pids-limit",
        "128",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "999:999",
        "--tmpfs",
        "/work:rw,uid=999,gid=999,mode=700,size=536870912",
        "--tmpfs",
        "/tmp:rw,mode=1777,size=16777216",
        "--mount",
        f"type=bind,source={inputs},target=/input,readonly",
        "--mount",
        f"type=bind,source={output},target=/output",
        "--entrypoint",
        "/bin/bash",
        IMAGE,
        "/input/guardian.sh",
        *arguments,
    ]
    write_json(directory / "container-command.json", command)
    process, cleanup_error = None, None
    begun = time.monotonic()
    started = now()
    try:
        if stop.is_set():
            raise Cancelled("Cancelled before native launch")
        with (directory / "docker.log").open("wb") as log:
            process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT
            )
            write_json(
                directory / "process.json",
                {"pid": process.pid, "container": name, "token": token},
            )
            on_started(name, process.pid)
            while process.poll() is None:
                if stop.wait(0.03):
                    raise Cancelled("Cancellation reached the owned recovery container")
                if time.monotonic() - begun > 110:
                    raise TimeoutError(
                        "Native recovery exceeded its 110-second process deadline"
                    )
                if (directory / "docker.log").stat().st_size > 2_000_000:
                    raise Rejected("Native command log exceeded 2 MB")
            if process.returncode:
                raise RuntimeError(
                    f"Native container exited {process.returncode}; inspect retained docker.log"
                )
        return {
            "container": name,
            "started_at": started,
            "elapsed_seconds": round(time.monotonic() - begun, 6),
            "returncode": process.returncode,
            "docker_cli_pid": process.pid,
            "limits": {
                "memory_bytes": 805306368,
                "cpus": 1.5,
                "pids": 128,
                "network": "none",
                "host_ports": [],
            },
        }
    finally:
        if process and process.stdin and not process.stdin.closed:
            process.stdin.close()
        try:
            if process and process.poll() is None:
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    remove_owned(name, token)
            remove_owned(name, token)
        except Exception as error:
            cleanup_error = str(error)
        finally:
            if process and process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            write_json(
                directory / "native-cleanup.json",
                {
                    "container": name,
                    "token": token,
                    "cleanup_error": cleanup_error,
                    "docker_cli_reaped": process is None or process.poll() is not None,
                    "stop_requested": stop.is_set(),
                },
            )
        if cleanup_error:
            raise RuntimeError(
                "Native cleanup could not be confirmed: " + cleanup_error
            )
