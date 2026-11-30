"""Acquire only the pinned Docker Official Image; no global PostgreSQL install."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pantry.contract import IMAGE  # noqa: E402
from pantry.native import provider  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    found = subprocess.run(
        ["docker", "image", "inspect", IMAGE],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=10,
    )
    if found.returncode:
        if args.verify_only:
            raise SystemExit("Pinned image is not available locally")
        subprocess.run(
            ["docker", "pull", IMAGE], stdin=subprocess.DEVNULL, check=True, timeout=180
        )
    runtime = provider()
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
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
            "--entrypoint",
            "postgres",
            IMAGE,
            "--version",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )
    runtime.update(
        {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "version": result.stdout.strip(),
            "source": "Docker Official Image maintained by the PostgreSQL Docker community; PostgreSQL upstream licence retained in sources/POSTGRESQL-COPYRIGHT.txt.",
        }
    )
    (ROOT / ".runtime").mkdir(exist_ok=True)
    (ROOT / ".runtime/native-provider.json").write_text(
        json.dumps(runtime, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps(runtime, indent=2))


if __name__ == "__main__":
    main()
