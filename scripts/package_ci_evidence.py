"""Copy bounded, readable native CI evidence; record omitted interrupted outputs.

No chmod, chown, container action, source deletion or symlink traversal occurs.
Run only after owned workers have stopped. Original retained files are untouched.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat

MAX_FILE = 64 * 1024 * 1024
MAX_TOTAL = 192 * 1024 * 1024
MAX_FILES = 1000


def wanted(relative):
    parts = relative.parts
    if parts[0] == "ci-native-evidence":
        return len(parts) == 2
    if parts == ("native-provider.json",):
        return True
    if parts[0] not in ("ci-native", "ci-lifecycle"):
        return False
    if "input" in parts or "accepted" in parts:
        return False
    return relative.suffix in (".json", ".jsonl", ".log", ".sqlite", ".sqlite-wal")


def package(runtime, destination, reader=None):
    runtime, destination = Path(runtime).resolve(), Path(destination).absolute()
    if destination.exists():
        raise ValueError("Choose an unused CI evidence directory")
    if not runtime.is_dir():
        raise ValueError("Runtime evidence directory is missing")
    destination.mkdir(parents=True)
    reader = reader or Path.read_bytes
    copied, skipped, errors = [], [], []
    total = 0
    for root_name in (
        "ci-native-evidence",
        "ci-native",
        "ci-lifecycle",
        "native-provider.json",
    ):
        source = runtime / root_name
        if not source.exists() and not source.is_symlink():
            skipped.append({"path": root_name, "reason": "not created by this run"})
            continue
        candidates = []
        if source.is_symlink():
            skipped.append({"path": root_name, "reason": "symlink is not traversed"})
            continue
        if source.is_file():
            candidates.append(source)
        else:

            def walk_error(error):
                errors.append(
                    {
                        "path": str(Path(error.filename).relative_to(runtime)),
                        "reason": type(error).__name__,
                        "errno": error.errno,
                    }
                )

            for directory, directories, names in os.walk(
                source, followlinks=False, onerror=walk_error
            ):
                current = Path(directory)
                for name in list(directories):
                    child = current / name
                    if child.is_symlink():
                        skipped.append(
                            {
                                "path": child.relative_to(runtime).as_posix(),
                                "reason": "symlink is not traversed",
                            }
                        )
                        directories.remove(name)
                    elif name in ("input", "accepted"):
                        skipped.append(
                            {
                                "path": child.relative_to(runtime).as_posix(),
                                "reason": "excluded: inputs and accepted artifacts are retained by the independent seven-case exporter",
                            }
                        )
                        directories.remove(name)
                candidates.extend(current / name for name in names)
        for path in sorted(candidates):
            relative = path.relative_to(runtime)
            if not wanted(relative):
                skipped.append(
                    {
                        "path": relative.as_posix(),
                        "reason": "outside diagnostic file allowlist",
                    }
                )
                continue
            try:
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode):
                    skipped.append(
                        {"path": relative.as_posix(), "reason": "not a regular file"}
                    )
                    continue
                if (
                    len(copied) >= MAX_FILES
                    or info.st_size > MAX_FILE
                    or total + info.st_size > MAX_TOTAL
                ):
                    skipped.append(
                        {
                            "path": relative.as_posix(),
                            "reason": "retention size/count bound",
                        }
                    )
                    continue
                raw = reader(path)
                if len(raw) > MAX_FILE or total + len(raw) > MAX_TOTAL:
                    skipped.append(
                        {
                            "path": relative.as_posix(),
                            "reason": "retention read-size bound",
                        }
                    )
                    continue
            except OSError as error:
                errors.append(
                    {
                        "path": relative.as_posix(),
                        "reason": type(error).__name__,
                        "errno": error.errno,
                    }
                )
                continue
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            copied.append(
                {
                    "path": relative.as_posix(),
                    "bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                }
            )
            total += len(raw)
    result = {
        "schema": "pantry-ci-retention/v1",
        "files": copied,
        "copied_bytes": total,
        "omitted": skipped,
        "unreadable": errors,
        "scope": "Exact readable files copied after qualification. Unreadable interrupted native output is recorded, not chmodded or silently claimed retained. SQLite files are raw diagnostic bytes, not a consistent online backup. Complete accepted native artifacts and independent proofs come from ci-native-evidence. This packaging step does not rerun or determine the success of native tests.",
    }
    (destination / "retention.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=Path(".runtime"))
    parser.add_argument("--output", type=Path, default=Path(".runtime/ci-upload"))
    args = parser.parse_args()
    result = package(args.runtime, args.output)
    print(
        json.dumps(
            {
                "copied": len(result["files"]),
                "unreadable": len(result["unreadable"]),
                "omitted": len(result["omitted"]),
            }
        )
    )


if __name__ == "__main__":
    main()
