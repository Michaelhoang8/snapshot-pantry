from concurrent.futures import ThreadPoolExecutor
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from pantry.artifacts import bundle, load, seal
from pantry.contract import Conflict, Rejected, canonical, decode, method, specification
from pantry.service import Owner, Service
from pantry.source import Catalog
from pantry.store import Store


class SourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog()

    def test_exact_full_catalog_types_and_half_open_counts(self):
        self.assertEqual(len(self.catalog.rows), 11489)
        self.assertEqual(len(self.catalog.by_id), 11489)
        self.assertEqual(
            sum(row["type"] == "earthquake" for row in self.catalog.rows), 11212
        )
        self.assertEqual(
            sum(row["type"] != "earthquake" for row in self.catalog.rows), 277
        )
        self.assertEqual(
            sum(row["horizontalError"] == "" for row in self.catalog.rows), 293
        )

    def test_negative_and_empty_lexemes_survive_materialization(self):
        import csv

        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            self.catalog.materialize(folder)
            with (folder / "rows.csv").open(encoding="utf-8", newline="") as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(
                [json.loads(row["source_record"]) for row in rows], self.catalog.rows
            )
            self.assertEqual((folder / "source.csv").read_bytes(), self.catalog.raw)

    def test_source_change_rejects_but_snapshot_never_reopens_changed_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            shutil.copyfile(
                self.catalog.directory / "manifest.json", folder / "manifest.json"
            )
            shutil.copyfile(
                self.catalog.directory / "usgs-2026-10.csv", folder / "usgs-2026-10.csv"
            )
            accepted = Catalog(folder)
            (folder / "usgs-2026-10.csv").write_bytes(b"changed")
            with self.assertRaises(Rejected):
                accepted.unchanged()
            (folder / "output").mkdir()
            accepted.materialize(folder / "output")
            self.assertEqual(
                (folder / "output/source.csv").read_bytes(), self.catalog.raw
            )
            with self.assertRaises(Rejected):
                Catalog(folder)


class ContractTests(unittest.TestCase):
    def test_closed_json_unicode_numeric_and_field_contracts(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":NaN}', b'"\xff"', b'"\\ud800"'):
            with self.assertRaises(Rejected):
                decode(raw)
        valid = {"kind": "capture", "title": "Capture", "delete_count": 100}
        self.assertEqual(specification(valid), valid)
        for update in (
            {"delete_count": True},
            {"delete_count": 101},
            {"title": "x\x7f"},
            {"title": "\ud800"},
            {"unexpected": 1},
        ):
            with self.assertRaises(Rejected):
                specification({**valid, **update})
        for fault in ([], {}, 1):
            with self.assertRaises(Rejected):
                specification(
                    {
                        "kind": "restore",
                        "title": "Test",
                        "capture_id": "a" * 32,
                        "target": "before_bulk_delete",
                        "fault": fault,
                    }
                )


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.store = Store(self.folder / "ledger.sqlite")
        self.payload = {
            "specification": {"kind": "capture", "title": "Test", "delete_count": 100},
            "source_id": "fixture",
            "method": {"id": "fixture"},
            "provider": {},
        }

    def test_concurrent_idempotent_admission_and_conflicting_key(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(
                pool.map(
                    lambda _: self.store.submit("same-key", self.payload), range(12)
                )
            )
        self.assertEqual(len({row[0] for row in results}), 1)
        self.assertEqual(sum(row[1] for row in results), 1)
        with self.assertRaises(Conflict):
            self.store.submit("same-key", {**self.payload, "source_id": "changed"})

    def test_queue_cap_and_cancelled_slot_reuse(self):
        ids = [self.store.submit(f"key-{index}", self.payload)[0] for index in range(3)]
        with self.assertRaises(Conflict):
            self.store.submit("fourth", self.payload)
        self.store.cancel(ids[0], 1)
        self.assertTrue(self.store.submit("fourth", self.payload)[1])

    def test_claim_token_cancel_fence_and_stale_revision(self):
        ident, _ = self.store.submit("key", self.payload)
        request = self.store.claim()
        with self.assertRaises(Conflict):
            self.store.finish(ident, "stale", "failed")
        with self.assertRaises(Conflict):
            self.store.cancel(ident, 1)
        self.store.cancel(ident, 2)
        with self.assertRaises(Conflict):
            self.store.finish(ident, request["attempt"], "completed", "manifest")
        self.store.finish(ident, request["attempt"], "cancelled")
        with self.assertRaises(Conflict):
            self.store.finish(ident, request["attempt"], "failed")

    def test_transaction_failure_rolls_back_job_and_event(self):
        with patch.object(self.store, "event", side_effect=OSError("injected")):
            with self.assertRaises(OSError):
                self.store.submit("key", self.payload)
        self.assertEqual(self.store.listing(), [])
        self.assertTrue(self.store.submit("key", self.payload)[1])

    def test_failed_begin_releases_connection(self):
        import sqlite3

        connection = sqlite3.connect(self.store.path)
        try:
            connection.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError):
                self.store.listing()
        finally:
            connection.rollback()
            connection.close()
        self.assertTrue(self.store.submit("key", self.payload)[1])


class ArtifactAndOwnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.request = {
            "id": "a" * 32,
            "source_id": "source",
            "method": {"id": "method"},
            "specification": {"kind": "capture"},
        }

    def test_exact_artifact_bytes_and_request_binding(self):
        (self.folder / "native.log").write_bytes(b"actual fixture bytes\n")
        digest = seal(
            self.folder, self.request, {"request": self.request, "outcome": "captured"}
        )
        _, _, snapshots = load(self.folder, self.request, digest)
        self.assertEqual(snapshots["native.log"], b"actual fixture bytes\n")
        with self.assertRaises(Rejected):
            load(self.folder, {**self.request, "source_id": "other"}, digest)
        (self.folder / "native.log").write_bytes(b"altered")
        with self.assertRaises(Rejected):
            load(self.folder, self.request, digest)

    def test_native_tar_rejects_alias_members_and_exact_member_budget(self):
        from io import BytesIO
        import tarfile

        def packed(names):
            output = BytesIO()
            with tarfile.open(fileobj=output, mode="w:gz") as archive:
                for name in names:
                    item = tarfile.TarInfo(name)
                    item.size = 2
                    archive.addfile(item, BytesIO(b"{}"))
            return output.getvalue()

        for alias in (
            "base//backup_manifest",
            "base/./backup_manifest",
            "./base/backup_manifest",
        ):
            with self.assertRaises(Rejected):
                bundle(packed(["base/backup_manifest", alias]), b"{}")
        names = ["base/backup_manifest"] + [f"archive/{index}" for index in range(3999)]
        self.assertEqual(bundle(packed(names), b"{}")["members"], 4000)
        with self.assertRaises(Rejected):
            bundle(packed([*names, "archive/overflow"]), b"{}")

    def test_malformed_nested_manifest_fails_closed(self):
        seal(self.folder, self.request, {"request": self.request})
        path = self.folder / "manifest.json"
        original = json.loads(path.read_bytes())
        for value in (None, [], True, {"bytes": "5", "sha256": "bad"}):
            changed = copy.deepcopy(original)
            changed["files"]["report.json"] = value
            path.write_bytes(canonical(changed))
            with self.assertRaises(Rejected):
                load(self.folder)
        path.write_bytes(b"[]")
        with self.assertRaises(Rejected):
            load(self.folder)

    def test_real_lifetime_lock_excludes_and_reacquires(self):
        first = Owner(self.folder / "owner.lock")
        try:
            with self.assertRaises(Conflict):
                Owner(self.folder / "owner.lock")
        finally:
            first.close()
        Owner(self.folder / "owner.lock").close()

    def test_initialization_failure_explicitly_releases_lock(self):
        with patch(
            "pantry.service.Catalog", side_effect=OSError("injected source failure")
        ):
            with self.assertRaises(OSError):
                Service(self.folder, start=False)
        Owner(self.folder / "owner.lock").close()

    def test_restart_reconciles_accepted_rename_before_terminal_commit(self):
        service = Service(self.folder, start=False)
        payload = {
            "specification": {
                "kind": "capture",
                "title": "Fixture",
                "delete_count": 20,
            },
            "source_id": service.catalog.source_id,
            "method": method(),
            "provider": {},
        }
        ident, _ = service.store.submit("fixture", payload)
        request = service.store.claim()
        destination = service.accepted / ident
        destination.mkdir()
        digest = seal(destination, request, {"request": request, "outcome": "captured"})
        service.close()
        recovered = Service(self.folder, start=False)
        try:
            row = recovered.store.get(ident)
            self.assertEqual(row["state"], "completed")
            self.assertEqual(row["manifest_sha"], digest)
            self.assertEqual(row["events"][-1]["kind"], "accepted-after-recovery")
        finally:
            recovered.close()


if __name__ == "__main__":
    unittest.main()
