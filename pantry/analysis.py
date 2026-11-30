"""Require actual native states and exact source/transaction row agreement."""

import csv
from io import StringIO
import json
import re

from .artifacts import bundle, read_bounded
from .contract import Rejected, TARGETS, canonical, sha


def lsn(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9A-F]{1,8}/[0-9A-F]{1,8}", value
    ):
        raise Rejected("Invalid native LSN")
    high, low = value.split("/")
    return (int(high, 16) << 32) + int(low, 16)


def records(raw):
    reader = csv.DictReader(StringIO(raw.decode("utf-8"), newline=""))
    if reader.fieldnames != ["event_id", "source_record", "local_note"]:
        raise Rejected("Native row export schema differs")
    result = []
    for row in reader:
        if (
            len(result) >= 20_000
            or set(row) != set(reader.fieldnames)
            or any(value is None for value in row.values())
        ):
            raise Rejected("Malformed or oversized native row export")
        result.append({**row, "source_record": json.loads(row["source_record"])})
    return result


def exact_rows(raw, expected):
    actual = records(raw)
    if actual != expected:
        raise Rejected(
            "Restored SQL records differ from exact source and authored transaction expectations"
        )
    return {
        "rows": len(actual),
        "canonical_sha256": sha(canonical(actual)),
        "source_fields_exact": True,
        "authored_notes_exact": True,
    }


def native_versions(output):
    values = (output / "versions.txt").read_text(encoding="utf-8").splitlines()
    if len(values) != 3 or not all(
        "18.7 (Debian 18.7-1.pgdg12+5)" in value for value in values
    ):
        raise Rejected("Actual native versions differ from the pinned runtime")
    return values


def analyze_capture(output, request, catalog):
    count = request["specification"]["delete_count"]
    checks = {
        target: exact_rows(
            read_bounded(output / filename), catalog.expected(target, count)
        )
        for target, filename in zip(
            TARGETS, ("imported.csv", "before-delete.csv", "after-delete.csv")
        )
    }
    points = [
        json.loads(line)
        for line in (output / "restore-points.jsonl").read_text().splitlines()
    ]
    if (
        [point["name"] for point in points] != list(TARGETS)
        or any(
            points[index]["rows"] != checks[target]["rows"]
            for index, target in enumerate(TARGETS)
        )
        or not lsn(points[0]["lsn"]) < lsn(points[1]["lsn"]) < lsn(points[2]["lsn"])
    ):
        raise Rejected("Named restore-point chronology differs")
    if [point["notes"] for point in points] != [0, 5, 0] or any(
        not re.fullmatch(r"[0-9A-F]{24}", point["wal_file"]) for point in points
    ):
        raise Rejected("Restore point state or WAL identity differs")
    manifest_raw = read_bounded(output / "backup_manifest.json", 2_000_000)
    backup_manifest = json.loads(manifest_raw)
    if (
        not backup_manifest.get("Files")
        or not backup_manifest.get("WAL-Ranges")
        or not all(
            item.get("Checksum-Algorithm") == "SHA256"
            for item in backup_manifest["Files"]
            if "Checksum" in item
        )
    ):
        raise Rejected("Backup lacks complete SHA256 manifest/WAL boundaries")
    for filename in ("verifybackup.log", "verifybackup-final.log"):
        if (output / filename).read_text().strip() != "backup successfully verified":
            raise Rejected("Native manifest verification did not succeed")
    status = json.loads((output / "primary-status.json").read_bytes())
    if (
        status["timeline_id"] != 1
        or status["wal_segment_size"] != "1MB"
        or any(
            status[key] != "on"
            for key in ("fsync", "synchronous_commit", "full_page_writes")
        )
        or status["archive_library"] != "basic_archive"
    ):
        raise Rejected("Native durability/archive settings differ")
    transactions = list(
        csv.DictReader(StringIO((output / "transactions.csv").read_text(), newline=""))
    )
    if [row["label"] for row in transactions] != [
        "local_review",
        "authored_bulk_delete",
    ] or [json.loads(row["affected_ids"]) for row in transactions] != [
        catalog.identifiers[:5],
        catalog.identifiers[:count],
    ]:
        raise Rejected("Authored transaction receipts differ")
    for row in transactions:
        if not row["xid"].isdigit() or not 0 < int(row["xid"]) < 2**64:
            raise Rejected("Invalid actual transaction identifier")
    wal = []
    for line in (output / "wal-inventory.txt").read_text().splitlines():
        name, size = line.split()
        if not re.fullmatch(r"[0-9A-F]{24}(?:\.[0-9A-F]{8}\.backup)?", name):
            raise Rejected("Unexpected WAL archive member")
        wal.append(
            {
                "file": name,
                "bytes": int(size),
                "kind": "history" if name.endswith(".backup") else "segment",
            }
        )
    if any(point["wal_file"] not in {item["file"] for item in wal} for point in points):
        raise Rejected("Named target is not covered by the retained WAL archive")
    return {
        "kind": "capture",
        "outcome": "captured",
        "versions": native_versions(output),
        "source_rows": len(catalog.rows),
        "points": points,
        "transactions": transactions,
        "rollback": {
            "authored_rows": 7,
            "committed": False,
            "verification": "All original source rows remain at before_bulk_delete, including the seven highest IDs deleted in an explicitly rolled-back transaction.",
        },
        "row_checks": checks,
        "primary": status,
        "backup": {
            "manifest_sha256": sha(manifest_raw),
            "wal_ranges": backup_manifest["WAL-Ranges"],
            "native_manifest_verified": True,
            **bundle(read_bounded(output / "base-and-wal.tar.gz"), manifest_raw),
        },
        "wal": wal,
    }


def analyze_restore(output, request, catalog):
    spec, capture = request["specification"], request["capture"]
    outcome = (output / "native-outcome.txt").read_text().strip()
    code = int((output / "verifybackup-exit.txt").read_text())
    base = {
        "kind": "restore",
        "outcome": outcome,
        "versions": native_versions(output),
        "target": capture["target"],
        "fault": spec["fault"],
        "capture_id": spec["capture_id"],
        "capture_manifest_sha256": capture["manifest_sha256"],
        "native_manifest_verified": code == 0,
    }
    if outcome == "backup-rejected":
        if (
            spec["fault"] != "corrupt-backup"
            or code == 0
            or (output / "restored.csv").exists()
            or "PG_VERSION" not in (output / "verifybackup.log").read_text()
        ):
            raise Rejected("Unexpected backup rejection or invented restored rows")
        return {
            **base,
            "rejection": "Native pg_verifybackup rejected the isolated modified copy before PostgreSQL startup.",
        }
    if outcome == "recovery-rejected":
        if (
            spec["fault"] not in ("missing-wal", "unreachable-target")
            or code != 0
            or int((output / "start-exit.txt").read_text()) == 0
            or (output / "restored.csv").exists()
            or "recovery ended before configured recovery target was reached"
            not in (output / "restore.log").read_text()
        ):
            raise Rejected("Unexpected recovery rejection or target outcome")
        if (
            spec["fault"] == "missing-wal"
            and (output / "withheld-wal.txt").read_text().strip()
            != capture["target"]["wal_file"]
        ):
            raise Rejected("Withheld WAL segment differs from the authored fault")
        return {
            **base,
            "rejection": "Native recovery stopped without reaching the configured target; no restored rows were accepted.",
        }
    if outcome != "restored" or spec["fault"] != "none" or code != 0:
        raise Rejected("Unexpected native restore outcome")
    status = json.loads((output / "recovery-status.json").read_bytes())
    promoted = json.loads((output / "promoted-status.json").read_bytes())
    check = exact_rows(
        read_bounded(output / "restored.csv"),
        catalog.expected(spec["target"], capture["delete_count"]),
    )
    if (
        status["recovery"] is not True
        or status["pause_state"] != "paused"
        or status["replay_lsn"] != capture["target"]["lsn"]
        or status["rows"] != check["rows"]
        or status["notes"] != capture["target"]["notes"]
        or promoted["timeline_id"] != 2
        or promoted["system_identifier"] != capture["system_identifier"]
    ):
        raise Rejected("Actual recovery pause, target LSN or promotion lineage differs")
    transactions = list(
        csv.DictReader(
            StringIO((output / "restored-transactions.csv").read_text(), newline="")
        )
    )
    expected_count = TARGETS.index(spec["target"])
    if transactions != capture["transactions"][:expected_count]:
        raise Rejected("Restored committed transaction ledger differs")
    return {
        **base,
        "recovery": status,
        "promoted": promoted,
        "row_check": check,
        "transactions": transactions,
        "comparison": {
            "original_current_rows": len(catalog.rows) - capture["delete_count"],
            "restored_rows": check["rows"],
            "recovered_rows": 0
            if spec["target"] == "after_bulk_delete"
            else capture["delete_count"],
            "source_fields_changed": 0,
            "restored_local_notes": status["notes"],
        },
    }


def analyze(output, request, catalog, native):
    data = (
        analyze_capture(output, request, catalog)
        if request["specification"]["kind"] == "capture"
        else analyze_restore(output, request, catalog)
    )
    return {
        "schema": "pantry-study/v1",
        "request": request,
        "native": native,
        **data,
        "scope": "Actual PostgreSQL physical backup/WAL recovery in an isolated local no-network container. Original USGS catalog fields are retained unchanged; notes, rollback, deletion and faults are authored local exercises. No cloud availability, operational earthquake updates, production disaster recovery or power-loss guarantee.",
    }
