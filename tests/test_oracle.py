"""Coherently rehashed mutations must still fail the independent replay."""

import copy
import csv
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from verify_recovery import canonical, digest, verify  # noqa: E402


class OracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence = ROOT / "evidence/native-portable"
        with zipfile.ZipFile(cls.evidence / "capture.zip") as archive:
            cls.capture = {name: archive.read(name) for name in archive.namelist()}

    def mutated(self, update):
        files = dict(self.capture)
        update(files)
        manifest = json.loads(files["manifest.json"])
        manifest["files"] = {
            name: {"bytes": len(raw), "sha256": digest(raw)}
            for name, raw in files.items()
            if name != "manifest.json"
        }
        request = json.loads(files["request.json"])
        manifest["method_id"] = request["method"]["id"]
        manifest["request_sha256"] = digest(canonical(request))
        files["manifest.json"] = canonical(manifest)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "mutated.zip"
            with zipfile.ZipFile(
                path, "w", compression=zipfile.ZIP_DEFLATED
            ) as archive:
                for name, raw in files.items():
                    archive.writestr(name, raw)
            with self.assertRaises(ValueError):
                verify(path)

    def test_exact_retained_capture_and_target_restore_pass(self):
        result = verify(
            self.evidence / "before_bulk_delete-none.zip",
            self.evidence / "capture.zip",
            receipt=self.evidence / "before_bulk_delete-none.json",
        )
        self.assertEqual(result["sql_rows_checked"], [11489])
        self.assertGreater(result["physical_files_sha256_checked"], 500)

    def test_coherently_rehashed_source_field_change_rejects(self):
        def mutate(files):
            reader = list(
                csv.DictReader(
                    StringIO(files["before-delete.csv"].decode(), newline="")
                )
            )
            record = json.loads(reader[0]["source_record"])
            record["mag"] = "99.0"
            reader[0]["source_record"] = json.dumps(record)
            output = StringIO(newline="")
            writer = csv.DictWriter(
                output, fieldnames=["event_id", "source_record", "local_note"]
            )
            writer.writeheader()
            writer.writerows(reader)
            files["before-delete.csv"] = output.getvalue().encode()

        self.mutated(mutate)

    def test_missing_method_inventory_cannot_bypass_source_binding(self):
        def mutate(files):
            request, report = (
                json.loads(files["request.json"]),
                json.loads(files["report.json"]),
            )
            request["method"]["files"] = {}
            request["method"]["id"] = digest(canonical({}))
            report["request"] = copy.deepcopy(request)
            files["request.json"], files["report.json"] = (
                canonical(request),
                canonical(report),
            )

        self.mutated(mutate)

    def test_changed_native_point_receipt_rejects(self):
        def mutate(files):
            report = json.loads(files["report.json"])
            report["points"][1]["lsn"] = report["points"][2]["lsn"]
            files["report.json"] = canonical(report)

        self.mutated(mutate)

    def test_false_cleanup_confirmation_rejects(self):
        def mutate(files):
            value = json.loads(files["native-cleanup.json"])
            value["docker_cli_reaped"] = False
            files["native-cleanup.json"] = canonical(value)

        self.mutated(mutate)

    def test_native_manifest_success_cannot_replace_checksum_evidence(self):
        def mutate(files):
            value = json.loads(files["backup_manifest.json"])
            next(row for row in value["Files"] if "Checksum" in row)["Checksum"] = (
                "0" * 64
            )
            files["backup_manifest.json"] = canonical(value)

        self.mutated(mutate)


if __name__ == "__main__":
    unittest.main()
