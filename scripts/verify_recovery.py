"""Independent stdlib replay of retained source, SQL exports and native receipts.

No pantry imports, database connections, Docker calls or report helper reuse.
Native WAL replay is evidenced by retained PostgreSQL logs/status, not reimplemented.
"""

import argparse
from collections import Counter
import csv
from datetime import datetime
import hashlib
from io import BytesIO, StringIO
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ("imported_baseline", "before_bulk_delete", "after_bulk_delete")
NOTE = "Authored local review; not a USGS update"
METHOD_FILES = {
    "pantry/contract.py",
    "pantry/source.py",
    "pantry/artifacts.py",
    "pantry/native.py",
    "pantry/analysis.py",
    "pantry/worker.py",
    "pantry/store.py",
    "pantry/service.py",
    "native/guardian.sh",
    "native/common.sh",
    "native/capture.sh",
    "native/restore.sh",
}
IMAGE = (
    "postgres@sha256:e7213419f07ddec4185ba84d357ab644cf19c52e7ef95ac59ff37cb6c8e1c763"
)


def require(condition, explanation):
    if not condition:
        raise ValueError(explanation)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode()


def document(raw):
    def pairs(items):
        answer = {}
        for key, value in items:
            require(key not in answer, "Duplicate JSON key")
            answer[key] = value
        return answer

    return json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=pairs,
        parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Nonfinite JSON")),
    )


def source(directory):
    manifest_bytes = (directory / "manifest.json").read_bytes()
    manifest = document(manifest_bytes)
    raw = (directory / "usgs-2026-10.csv").read_bytes()
    require(
        digest(raw) == manifest["csv"]["sha256"]
        and len(raw) == manifest["csv"]["bytes"],
        "Original source bytes differ",
    )
    parsed = list(csv.DictReader(StringIO(raw.decode("utf-8-sig"), newline="")))
    require(len(parsed) == 11489 == manifest["rows"], "Source row count differs")
    by_id = {row["id"]: row for row in parsed}
    require(len(by_id) == len(parsed), "Duplicate source ID")
    for row in parsed:
        instant = datetime.fromisoformat(row["time"].replace("Z", "+00:00"))
        require(
            instant.utcoffset().total_seconds() == 0
            and (instant.year, instant.month) == (2026, 10),
            "Source is outside half-open October UTC",
        )
    return {
        "raw": raw,
        "id": digest(manifest_bytes),
        "rows": by_id,
        "ids": sorted(by_id),
        "types": dict(Counter(row["type"] for row in parsed)),
    }


def package(path):
    if path.is_dir():
        files = {
            item.name: item.read_bytes()
            for item in path.iterdir()
            if item.is_file() and not item.is_symlink()
        }
        require(
            len(files) == len(list(path.iterdir())),
            "Artifact directory contains a non-file",
        )
    else:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            require(
                len(entries) <= 41
                and len({item.filename for item in entries}) == len(entries),
                "Duplicate or excessive ZIP members",
            )
            require(
                sum(item.file_size for item in entries) <= 64_000_000,
                "Oversized artifact ZIP",
            )
            require(
                all(
                    re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", item.filename)
                    for item in entries
                ),
                "Unsupported ZIP member",
            )
            files = {item.filename: archive.read(item) for item in entries}
    manifest = document(files["manifest.json"])
    require(
        manifest["schema"] == "pantry-artifact/v1"
        and set(files) == set(manifest["files"]) | {"manifest.json"},
        "Artifact inventory differs",
    )
    for name, entry in manifest["files"].items():
        require(
            entry == {"bytes": len(files[name]), "sha256": digest(files[name])},
            "Artifact byte identity differs: " + name,
        )
    report, request = document(files["report.json"]), document(files["request.json"])
    require(
        report["schema"] == "pantry-study/v1" and report["request"] == request,
        "Report request binding differs",
    )
    require(
        manifest["request_sha256"] == digest(canonical(request)),
        "Canonical request hash differs",
    )
    require(
        manifest["source_id"] == request["source_id"]
        and manifest["method_id"] == request["method"]["id"],
        "Source/method inventory binding differs",
    )
    require(
        request["method"]["id"] == digest(canonical(request["method"]["files"])),
        "Method identity differs",
    )
    return {
        "files": files,
        "manifest": manifest,
        "report": report,
        "request": request,
        "manifest_sha256": digest(files["manifest.json"]),
    }


def rows(raw):
    reader = csv.DictReader(StringIO(raw.decode(), newline=""))
    require(
        reader.fieldnames == ["event_id", "source_record", "local_note"],
        "SQL export columns differ",
    )
    result = [
        {**row, "source_record": document(row["source_record"].encode())}
        for row in reader
    ]
    ids = [row["event_id"] for row in result]
    require(ids == sorted(set(ids)), "SQL IDs are not unique and strictly ordered")
    return result


def expected(data, target, deleted):
    selected = data["ids"][deleted:] if target == TARGETS[2] else data["ids"]
    notes = set(data["ids"][:5]) if target == TARGETS[1] else set()
    return [
        {
            "event_id": ident,
            "source_record": data["rows"][ident],
            "local_note": NOTE if ident in notes else "",
        }
        for ident in selected
    ]


def check_rows(raw, data, target, deleted, claimed):
    actual = rows(raw)
    require(
        actual == expected(data, target, deleted),
        "SQL source fields, membership or authored notes differ at " + target,
    )
    require(
        claimed
        == {
            "rows": len(actual),
            "canonical_sha256": digest(canonical(actual)),
            "source_fields_exact": True,
            "authored_notes_exact": True,
        },
        "Derived row-check receipt differs",
    )
    return len(actual)


def lsn(text):
    require(
        isinstance(text, str) and re.fullmatch(r"[0-9A-F]{1,8}/[0-9A-F]{1,8}", text),
        "Invalid LSN",
    )
    high, low = (int(part, 16) for part in text.split("/"))
    return high * 2**32 + low


def backup(files, report):
    raw = files["base-and-wal.tar.gz"]
    manifest_bytes = files["backup_manifest.json"]
    native = document(manifest_bytes)
    accepted, total = {}, 0
    with tarfile.open(fileobj=BytesIO(raw), mode="r:gz") as archive:
        for item in archive:
            path = PurePosixPath(item.name)
            normalized = (
                item.name[:-1]
                if item.isdir() and item.name.endswith("/")
                else item.name
            )
            require(
                normalized == path.as_posix()
                and path.parts[0] in ("base", "archive")
                and ".." not in path.parts
                and not path.is_absolute(),
                "Unsafe tar path",
            )
            require(
                normalized not in accepted
                and len(accepted) < 4000
                and (item.isfile() or item.isdir()),
                "Duplicate/link/excessive tar member",
            )
            total += item.size
            require(
                total <= 256_000_000 and item.size <= 32_000_000,
                "Oversized native archive",
            )
            accepted[normalized] = (
                archive.extractfile(item).read() if item.isfile() else None
            )
    require(
        accepted["base/backup_manifest"] == manifest_bytes,
        "Native manifest differs inside bundle",
    )
    checked = 0
    for entry in native["Files"]:
        raw_file = accepted["base/" + entry["Path"]]
        require(
            raw_file is not None and len(raw_file) == entry["Size"],
            "Physical base-backup file size differs",
        )
        if "Checksum" in entry:
            require(
                entry["Checksum-Algorithm"] == "SHA256"
                and digest(raw_file) == entry["Checksum"],
                "Physical base-backup file checksum differs",
            )
            checked += 1
    require(checked > 500, "Expected complete native backup checksums")
    require(
        report["backup"]
        == {
            "manifest_sha256": digest(manifest_bytes),
            "wal_ranges": native["WAL-Ranges"],
            "native_manifest_verified": True,
            "members": len(accepted),
            "unpacked_bytes": total,
            "sha256": digest(raw),
        },
        "Backup summary differs",
    )
    for point in report["points"]:
        position = lsn(point["lsn"])
        # PostgreSQL's file-name function reports the previous segment on a boundary.
        segment = (position - 1) // 1048576
        expected_name = f"00000001{segment // 4096:08X}{segment % 4096:08X}"
        require(
            point["wal_file"] == expected_name
            and len(accepted["archive/" + expected_name]) == 1048576,
            "Restore LSN is not covered by the captured WAL file",
        )
    return checked


def verify(
    path, capture_path=None, source_dir=ROOT / "sources", method_root=ROOT, receipt=None
):
    data, current = source(source_dir), package(path)
    report, request, files = current["report"], current["request"], current["files"]
    require(
        set(request["method"]["files"]) == METHOD_FILES
        and request["method"]["image"] == IMAGE
        and request["provider"]["image"] == IMAGE,
        "Exact analytical/native inventory differs",
    )
    require(
        report["kind"] == request["specification"]["kind"],
        "Operation kind differs from admission",
    )
    require(
        request["source_id"] == data["id"],
        "Admitted source differs from exact frozen publisher manifest",
    )
    for name, claimed in request["method"]["files"].items():
        require(
            digest((method_root / name).read_bytes()) == claimed,
            "Analytical source snapshot differs: " + name,
        )
    require(
        report["native"]["returncode"] == 0
        and report["native"]["limits"]
        == {
            "memory_bytes": 805306368,
            "cpus": 1.5,
            "pids": 128,
            "network": "none",
            "host_ports": [],
        },
        "Native execution receipt differs",
    )
    cleanup = document(files["native-cleanup.json"])
    require(
        cleanup["cleanup_error"] is None
        and cleanup["docker_cli_reaped"] is True
        and cleanup["stop_requested"] is False
        and cleanup["token"] == request["attempt"]
        and cleanup["container"] == report["native"]["container"],
        "Native cleanup was not confirmed",
    )
    native_versions = files["versions.txt"].decode().splitlines()
    require(
        report["versions"] == native_versions
        and len(native_versions) == 3
        and all("18.7 (Debian 18.7-1.pgdg12+5)" in value for value in native_versions),
        "Native tool versions differ",
    )
    counts, checksums = [], 0
    if report["kind"] == "capture":
        deleted = request["specification"]["delete_count"]
        require(
            deleted in (20, 100, 250) and report["outcome"] == "captured",
            "Capture contract differs",
        )
        for target, name in zip(
            TARGETS, ("imported.csv", "before-delete.csv", "after-delete.csv")
        ):
            counts.append(
                check_rows(
                    files[name], data, target, deleted, report["row_checks"][target]
                )
            )
        points = [document(line) for line in files["restore-points.jsonl"].splitlines()]
        require(
            points == report["points"]
            and [p["name"] for p in points] == list(TARGETS)
            and [p["rows"] for p in points] == counts
            and [p["notes"] for p in points] == [0, 5, 0],
            "Named restore-point state differs",
        )
        require(
            lsn(points[0]["lsn"]) < lsn(points[1]["lsn"]) < lsn(points[2]["lsn"]),
            "Restore LSN order differs",
        )
        transactions = list(
            csv.DictReader(StringIO(files["transactions.csv"].decode(), newline=""))
        )
        require(
            transactions == report["transactions"]
            and [t["label"] for t in transactions]
            == ["local_review", "authored_bulk_delete"]
            and [json.loads(t["affected_ids"]) for t in transactions]
            == [data["ids"][:5], data["ids"][:deleted]],
            "Committed transaction membership differs",
        )
        require(
            int(transactions[0]["xid"]) < int(transactions[1]["xid"]),
            "Transaction order differs",
        )
        require(
            files["verifybackup.log"].strip()
            == files["verifybackup-final.log"].strip()
            == b"backup successfully verified",
            "Native base-backup verification did not pass",
        )
        primary = document(files["primary-status.json"])
        require(
            primary == report["primary"]
            and primary["timeline_id"] == 1
            and primary["wal_segment_size"] == "1MB"
            and all(
                primary[key] == "on"
                for key in ("fsync", "full_page_writes", "synchronous_commit")
            ),
            "Captured native settings differ",
        )
        checksums = backup(files, report)
    else:
        require(
            report["kind"] == "restore" and capture_path is not None,
            "Restore needs its original accepted capture",
        )
        capture_result = verify(
            capture_path, source_dir=source_dir, method_root=method_root
        )
        capture = package(capture_path)
        parent = capture["report"]
        spec = request["specification"]
        index = TARGETS.index(spec["target"])
        point = parent["points"][index]
        require(
            capture["request"]["id"] == spec["capture_id"] == report["capture_id"]
            and capture["manifest_sha256"]
            == report["capture_manifest_sha256"]
            == request["capture"]["manifest_sha256"],
            "Capture lineage differs",
        )
        require(
            request["capture"]
            == {
                "manifest_sha256": capture["manifest_sha256"],
                "target": point,
                "delete_count": parent["request"]["specification"]["delete_count"],
                "system_identifier": parent["primary"]["system_identifier"],
                "transactions": parent["transactions"],
            },
            "Frozen restore inputs differ",
        )
        require(
            report["target"] == point and report["fault"] == spec["fault"],
            "Report target/fault differs from request",
        )
        outcome = files["native-outcome.txt"].decode().strip()
        code = int(files["verifybackup-exit.txt"])
        require(
            outcome == report["outcome"]
            and report["native_manifest_verified"] == (code == 0),
            "Native outcome/verification differs",
        )
        if spec["fault"] == "none":
            require(
                outcome == "restored" and code == 0,
                "Expected an actual successful restore",
            )
            counts.append(
                check_rows(
                    files["restored.csv"],
                    data,
                    spec["target"],
                    request["capture"]["delete_count"],
                    report["row_check"],
                )
            )
            status, promoted = (
                document(files["recovery-status.json"]),
                document(files["promoted-status.json"]),
            )
            require(
                status
                == report["recovery"]
                == {
                    "recovery": True,
                    "pause_state": "paused",
                    "replay_lsn": point["lsn"],
                    "rows": point["rows"],
                    "notes": point["notes"],
                },
                "Replay did not pause at the exact recorded target",
            )
            require(
                promoted == report["promoted"]
                and promoted["timeline_id"] == 2
                and promoted["system_identifier"]
                == parent["primary"]["system_identifier"],
                "Promotion lineage differs",
            )
            transactions = list(
                csv.DictReader(
                    StringIO(files["restored-transactions.csv"].decode(), newline="")
                )
            )
            require(
                transactions
                == report["transactions"]
                == parent["transactions"][:index],
                "Restored transaction visibility differs",
            )
            deleted = request["capture"]["delete_count"]
            require(
                report["comparison"]
                == {
                    "original_current_rows": len(data["rows"]) - deleted,
                    "restored_rows": point["rows"],
                    "recovered_rows": 0 if index == 2 else deleted,
                    "source_fields_changed": 0,
                    "restored_local_notes": point["notes"],
                },
                "Derived comparison differs",
            )
        elif spec["fault"] == "corrupt-backup":
            require(
                outcome == "backup-rejected"
                and code != 0
                and b"PG_VERSION" in files["verifybackup.log"]
                and "restored.csv" not in files,
                "Corrupt backup was not rejected before accepting rows",
            )
        else:
            require(
                spec["fault"] in ("missing-wal", "unreachable-target")
                and outcome == "recovery-rejected"
                and code == 0
                and int(files["start-exit.txt"]) != 0
                and b"recovery ended before configured recovery target was reached"
                in files["restore.log"]
                and "restored.csv" not in files,
                "Incomplete recovery was not rejected",
            )
            if spec["fault"] == "missing-wal":
                require(
                    files["withheld-wal.txt"].decode().strip() == point["wal_file"],
                    "Withheld WAL identity differs",
                )
        checksums = capture_result["physical_files_sha256_checked"]
    if receipt:
        exported = document(receipt.read_bytes())
        ledger = exported["ledger"]
        require(
            exported["report"] == report
            and exported["manifest"] == current["manifest"],
            "Browser receipt differs from artifact bytes",
        )
        require(
            ledger["request"] == request
            and ledger["manifest_sha"] == current["manifest_sha256"]
            and ledger["id"] == request["id"],
            "Durable ledger binding differs",
        )
        require(
            ledger["state"]
            == ("rejected" if report["outcome"].endswith("rejected") else "completed"),
            "Durable terminal state differs",
        )
    return {
        "schema": "pantry-independent-replay/v1",
        "job_id": request["id"],
        "outcome": report["outcome"],
        "artifact_manifest_sha256": current["manifest_sha256"],
        "source_sha256": digest(data["raw"]),
        "source_id": data["id"],
        "source_rows": len(data["rows"]),
        "source_types": data["types"],
        "sql_rows_checked": counts,
        "physical_files_sha256_checked": checksums,
        "method_id": request["method"]["id"],
        "receipt_checked": receipt is not None,
        "passed": True,
        "scope": "Independent stdlib source/SQL/manifest replay. Physical base-file SHA256 checks are recomputed; PostgreSQL's retained native logs/status evidence WAL replay. This verifier does not implement a WAL decoder or rerun a database.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--receipt", type=Path)
    parser.add_argument("--method-root", type=Path, default=ROOT)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    result = verify(
        args.artifact, args.capture, method_root=args.method_root, receipt=args.receipt
    )
    raw = json.dumps(result, indent=2) + "\n"
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(raw, encoding="utf-8", newline="\n")
    print(raw)


if __name__ == "__main__":
    main()
