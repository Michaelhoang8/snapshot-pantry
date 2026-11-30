"""Actual Linux UID-mismatch probe; no PostgreSQL process or host permission edits."""

import hashlib
from pathlib import Path
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pantry.contract import IMAGE, now, write_json  # noqa: E402
from pantry.native import control, remove_owned  # noqa: E402


def main():
    token = uuid.uuid4().hex
    name = "snapshot-pantry-permissions-" + token[:12]
    directory = ROOT / "evidence/linux-permissions"
    directory.mkdir(parents=True, exist_ok=False)
    script = "mkdir /tmp/outputs; chmod 777 /tmp/outputs; printf public-data-proof > /tmp/outputs/backup_manifest.json; chmod 600 /tmp/outputs/backup_manifest.json; ln -s /etc/passwd /tmp/outputs/not-a-regular-file; printf ready; read -r ignored"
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
        "64m",
        "--memory-swap",
        "64m",
        "--cpus",
        "1",
        "--pids-limit",
        "32",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "999:999",
        "--tmpfs",
        "/tmp:rw,mode=1777,size=8388608",
        "--entrypoint",
        "/bin/bash",
        IMAGE,
        "-c",
        script,
    ]
    process = subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    try:
        # Docker control calls are bounded; wait until the exact owned process is ready.
        import time

        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            ready = control(
                [
                    "exec",
                    "--user",
                    "999:999",
                    name,
                    "test",
                    "-f",
                    "/tmp/outputs/backup_manifest.json",
                ],
                check=False,
            )
            if ready.returncode == 0:
                break
            if process.poll() is not None:
                raise RuntimeError("Permission probe container exited early")
            time.sleep(0.05)
        else:
            raise TimeoutError("Permission probe readiness")
        before = control(
            [
                "exec",
                "--user",
                "1001:1001",
                name,
                "cat",
                "/tmp/outputs/backup_manifest.json",
            ],
            check=False,
        )
        if before.returncode == 0 or b"Permission denied" not in before.stderr:
            raise AssertionError(
                "Expected UID 1001 to be unable to read UID 999 mode 0600"
            )
        passwd_before = control(
            ["exec", "--user", "999:999", name, "stat", "-c", "%a", "/etc/passwd"]
        ).stdout
        control(
            [
                "exec",
                "--user",
                "999:999",
                name,
                "find",
                "-P",
                "/tmp/outputs",
                "-mindepth",
                "1",
                "-maxdepth",
                "1",
                "-type",
                "f",
                "-exec",
                "chmod",
                "a+r",
                "--",
                "{}",
                "+",
            ]
        )
        after = control(
            [
                "exec",
                "--user",
                "1001:1001",
                name,
                "cat",
                "/tmp/outputs/backup_manifest.json",
            ]
        )
        mode = (
            control(
                [
                    "exec",
                    "--user",
                    "999:999",
                    name,
                    "stat",
                    "-c",
                    "%a",
                    "/tmp/outputs/backup_manifest.json",
                ]
            )
            .stdout.decode()
            .strip()
        )
        passwd_after = control(
            ["exec", "--user", "999:999", name, "stat", "-c", "%a", "/etc/passwd"]
        ).stdout
        if (
            after.stdout != b"public-data-proof"
            or mode != "644"
            or passwd_before != passwd_after
        ):
            raise AssertionError("Readability fix changed bytes or followed a symlink")
        write_json(
            directory / "probe.json",
            {
                "recorded_at": now(),
                "image": IMAGE,
                "command": command,
                "before": {
                    "reader_uid": 1001,
                    "owner_uid": 999,
                    "mode": "600",
                    "exit": before.returncode,
                    "stderr": before.stderr.decode(),
                },
                "after": {
                    "mode": mode,
                    "exit": after.returncode,
                    "bytes_sha256": hashlib.sha256(after.stdout).hexdigest(),
                },
                "symlink_target_mode_unchanged": True,
                "scope": "Actual Linux permission check in one owned 64 MiB no-network container. The fixture is authored public text, not native recovery. It reproduces the same UID/mode mismatch as a Linux host reading container-created 0600 output; no host path permissions are changed.",
            },
        )
    finally:
        if process.stdin and not process.stdin.closed:
            process.stdin.close()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            remove_owned(name, token)
            process.wait(timeout=5)
        remove_owned(name, token)
        process.stdout.close()
        process.stderr.close()
    print("Linux UID mismatch and regular-file-only readability fix passed")


if __name__ == "__main__":
    main()
