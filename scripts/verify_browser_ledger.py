"""Read-only online SQLite backup, then exact downloaded-receipt reconciliation."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3


def reconcile(workspace, snapshot, report_path, receipts, cancelled=None):
    if snapshot.exists() or report_path.exists():
        raise ValueError("Use new output paths; earlier browser evidence is immutable")
    source = sqlite3.connect(
        (workspace.resolve() / "ledger.sqlite").as_uri() + "?mode=ro", uri=True
    )
    destination = sqlite3.connect(snapshot)
    try:
        source.backup(destination)
        # This changes only the new backup's journal mode, avoiding transient sidecars.
        destination.execute("PRAGMA journal_mode=DELETE")
    finally:
        destination.close()
        source.close()
    connection = sqlite3.connect(
        snapshot.resolve().as_uri() + "?mode=ro&immutable=1", uri=True
    )
    connection.row_factory = sqlite3.Row
    checks = []
    try:

        def row(ident):
            current = dict(
                connection.execute("SELECT * FROM jobs WHERE id=?", (ident,)).fetchone()
            )
            current["payload"], current["request"] = (
                json.loads(current["payload"]),
                json.loads(current["request"]),
            )
            current["events"] = [
                dict(item, detail=json.loads(item["detail"]))
                for item in connection.execute(
                    "SELECT * FROM events WHERE job_id=? ORDER BY sequence", (ident,)
                )
            ]
            return current

        for receipt_path in receipts:
            raw = receipt_path.read_bytes()
            receipt = json.loads(raw)
            current = row(receipt["ledger"]["id"])
            if current != receipt["ledger"]:
                raise ValueError(
                    "Downloaded ledger differs from consistent SQLite snapshot"
                )
            checks.append(
                {
                    "receipt": receipt_path.name,
                    "receipt_sha256": hashlib.sha256(raw).hexdigest(),
                    "job_id": current["id"],
                    "state": current["state"],
                    "manifest_sha256": current["manifest_sha"],
                    "durable_ledger_exact": True,
                }
            )
        if cancelled:
            captured = json.loads(cancelled.read_bytes())
            current = row(captured["ledger"]["id"])
            if (
                current != captured["ledger"]
                or current["state"] != "cancelled"
                or current["manifest_sha"] is not None
            ):
                raise ValueError(
                    "Cancellation record differs from consistent SQLite snapshot"
                )
            checks.append(
                {
                    "job_id": current["id"],
                    "state": "cancelled",
                    "manifest_sha256": None,
                    "durable_ledger_exact": True,
                    "scope": "Claimed Python worker cancelled before native launch, as established by the separately retained exact worker-result file.",
                }
            )
    finally:
        connection.close()
    report = {
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "sqlite_backup_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        "sqlite_backup_bytes": snapshot.stat().st_size,
        "checks": checks,
        "scope": "Independent stdlib read-only online backup of the active demo workspace, then exact comparison of downloaded receipt payloads, requests, state, accepted manifest and ordered events. Only the new backup is changed to DELETE journal mode. Earlier snapshots and live source database are unchanged.",
    }
    report_path.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, action="append", required=True)
    parser.add_argument("--cancelled", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            reconcile(
                args.workspace, args.snapshot, args.report, args.receipt, args.cancelled
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
