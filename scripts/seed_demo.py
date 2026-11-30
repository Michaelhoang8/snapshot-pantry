"""Create real native captures/restores; no prerecorded results are invented."""

import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pantry.service import Service  # noqa: E402


def wait(service, ident, timeout=150):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        row = service.store.get(ident)
        if row["state"] not in ("queued", "running", "cancelling"):
            if row["state"] not in ("completed", "rejected"):
                raise RuntimeError(row["error"] or row["state"])
            return row
        time.sleep(0.05)
    raise TimeoutError("Native seed job did not finish within its budget")


def seed(service):
    ident, _ = service.submit(
        "seed-capture",
        {
            "kind": "capture",
            "title": "October catalog / local change history",
            "delete_count": 100,
        },
    )
    results = [wait(service, ident)]
    for target, fault, title in (
        ("imported_baseline", "none", "Imported baseline / restored"),
        ("after_bulk_delete", "none", "Committed deletion / restored"),
        ("before_bulk_delete", "none", "Before the deletion / restored"),
        ("before_bulk_delete", "corrupt-backup", "Backup integrity / rejected"),
        ("before_bulk_delete", "missing-wal", "Missing WAL / rejected"),
        ("after_bulk_delete", "unreachable-target", "Unrecorded target / rejected"),
    ):
        current, _ = service.submit(
            "seed-" + target + "-" + fault,
            {
                "kind": "restore",
                "title": title,
                "capture_id": ident,
                "target": target,
                "fault": fault,
            },
        )
        results.append(wait(service, current))
        print(
            json.dumps({"id": current, "title": title, "state": results[-1]["state"]}),
            flush=True,
        )
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=ROOT / ".runtime/demo")
    args = parser.parse_args()
    service = Service(args.workspace)
    try:
        seed(service)
    finally:
        service.close()


if __name__ == "__main__":
    main()
