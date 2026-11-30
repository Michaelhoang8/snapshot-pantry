"""CI packaging preserves readable bytes without changing interrupted output modes."""

import errno
import hashlib
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

MODULE = Path(__file__).resolve().parents[1] / "scripts/package_ci_evidence.py"
spec = importlib.util.spec_from_file_location("ci_retention", MODULE)
retention = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retention)


class RetentionTests(unittest.TestCase):
    def fixture(self, root):
        runtime = root / "runtime"
        stage = runtime / "ci-lifecycle/hard-owner-loss/staging/test/output"
        stage.mkdir(parents=True)
        (stage / "primary.log").write_bytes(b"native interrupted log\n")
        (stage.parent / "worker.log").write_bytes(b"actual worker log\n")
        (runtime / "ci-lifecycle/qualification.json").write_bytes(b'{"cases":[]}\n')
        native = runtime / "ci-native-evidence"
        native.mkdir()
        (native / "capture.zip").write_bytes(b"retained exact archive fixture")
        return runtime, stage / "primary.log"

    def test_read_failure_does_not_mask_proofs_or_change_originals(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Windows runner TEMP may use an alias; match the packager's
            # canonical traversal so this fault injection actually executes.
            root = Path(tmp).resolve()
            runtime, blocked = self.fixture(root)
            before = blocked.read_bytes()

            def read(path):
                if path == blocked:
                    raise PermissionError(errno.EACCES, "Permission denied", str(path))
                return path.read_bytes()

            result = retention.package(runtime, root / "upload", reader=read)
            self.assertEqual(
                result["unreadable"],
                [
                    {
                        "path": blocked.relative_to(runtime).as_posix(),
                        "reason": "PermissionError",
                        "errno": errno.EACCES,
                    }
                ],
            )
            self.assertEqual(blocked.read_bytes(), before)
            self.assertEqual(len(result["files"]), 3)
            for item in result["files"]:
                raw = (root / "upload" / item["path"]).read_bytes()
                self.assertEqual(raw, (runtime / item["path"]).read_bytes())
                self.assertEqual(hashlib.sha256(raw).hexdigest(), item["sha256"])
            with self.assertRaises(ValueError):
                retention.package(runtime, root / "upload")

    def test_absent_early_failure_outputs_are_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            result = retention.package(runtime, Path(tmp) / "upload")
            self.assertEqual(len(result["omitted"]), 4)
            self.assertEqual(result["files"], [])

    @unittest.skipIf(os.name == "nt", "POSIX permission and symlink semantics")
    def test_actual_unreadable_file_and_symlink_are_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime, blocked = self.fixture(root)
            blocked.chmod(0)
            link = blocked.parent / "external.log"
            link.symlink_to("/etc/passwd")
            try:
                result = retention.package(runtime, root / "upload")
                if os.geteuid() != 0:
                    self.assertEqual(len(result["unreadable"]), 1)
                self.assertEqual(blocked.stat().st_mode & 0o777, 0)
                self.assertTrue(
                    any(
                        item["reason"] == "not a regular file"
                        for item in result["omitted"]
                    )
                )
                self.assertFalse((root / "upload" / link.relative_to(runtime)).exists())
            finally:
                blocked.chmod(0o600)

    def test_input_and_accepted_directories_are_explicitly_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime, _ = self.fixture(root)
            for name in ("input", "accepted"):
                folder = runtime / "ci-native" / name
                folder.mkdir(parents=True)
                (folder / "source.json").write_text("{}")
            result = retention.package(runtime, root / "upload")
            self.assertEqual(
                len(
                    [
                        item
                        for item in result["omitted"]
                        if "excluded:" in item["reason"]
                    ]
                ),
                2,
            )
            self.assertEqual(len(result["files"]), 4)


if __name__ == "__main__":
    unittest.main()
