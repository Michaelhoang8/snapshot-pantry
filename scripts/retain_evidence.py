"""Retain exact accepted native packages and independently verify each one."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pantry.artifacts import archive, load  # noqa: E402
from pantry.contract import method, now, sha, write_json  # noqa: E402
from pantry.store import Store  # noqa: E402
from verify_recovery import verify  # noqa: E402


def retain(workspace, destination):
    if destination.exists():
        raise ValueError(
            "Choose an unused evidence directory; retained bytes are immutable"
        )
    destination.mkdir(parents=True)
    store = Store(workspace / "ledger.sqlite")
    jobs = sorted(store.listing(), key=lambda row: row["created"])
    if len(jobs) != 7 or any(
        row["state"] not in ("completed", "rejected") for row in jobs
    ):
        raise ValueError("Expected exactly seven completed/rejected native seed cases")
    capture = next(
        row for row in jobs if row["payload"]["specification"]["kind"] == "capture"
    )
    outputs, captured = [], None
    for row in [capture, *(item for item in jobs if item["id"] != capture["id"])]:
        report, manifest, snapshots = load(
            workspace / "accepted" / row["id"], row["request"], row["manifest_sha"]
        )
        if row["request"]["method"] != method():
            raise ValueError("Native evidence does not bind the current source")
        spec = row["request"]["specification"]
        label = (
            "capture"
            if spec["kind"] == "capture"
            else spec["target"] + "-" + spec["fault"]
        )
        bundle_path = destination / (label + ".zip")
        receipt_path = destination / (label + ".json")
        bundle_path.write_bytes(archive(snapshots))
        write_json(
            receipt_path,
            {"report": report, "manifest": manifest, "ledger": store.get(row["id"])},
        )
        if spec["kind"] == "capture":
            captured = bundle_path
        result = verify(
            bundle_path,
            captured if spec["kind"] == "restore" else None,
            receipt=receipt_path,
        )
        write_json(destination / (label + "-verification.json"), result)
        outputs.append(
            {
                "label": label,
                "id": row["id"],
                "state": row["state"],
                "outcome": report["outcome"],
                "archive": {
                    "file": bundle_path.name,
                    "bytes": bundle_path.stat().st_size,
                    "sha256": sha(bundle_path.read_bytes()),
                },
                "receipt": {
                    "file": receipt_path.name,
                    "sha256": sha(receipt_path.read_bytes()),
                },
                "verification": result,
            }
        )
        print(label + " independently verified", flush=True)
    write_json(
        destination / "index.json",
        {
            "schema": "pantry-native-evidence/v1",
            "retained_at": now(),
            "method": method(),
            "cases": outputs,
            "scope": "Seven actual local serial PostgreSQL experiments. SQL snapshots, native logs, physical backup and WAL bytes are retained in exact-member ZIP packages. No source records were invented; all local changes and faults are authored exercises.",
        },
    )
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "evidence/native")
    args = parser.parse_args()
    retain(args.workspace.resolve(), args.output.resolve())


if __name__ == "__main__":
    main()
