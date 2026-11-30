"""Check retained proof bindings and write a complete publishable file inventory."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pantry.contract import method, now  # noqa: E402
from verify_recovery import verify  # noqa: E402


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-screenshots", action="store_true")
    args = parser.parse_args()
    current = method()
    native_dir = ROOT / "evidence/native-portable"
    index = json.loads((native_dir / "index.json").read_bytes())
    if index["method"] != current or len(index["cases"]) != 7:
        raise ValueError(
            "Native evidence does not cover the current method/seven cases"
        )
    proofs = []
    for case in index["cases"]:
        artifact, receipt = (
            native_dir / case["archive"]["file"],
            native_dir / case["receipt"]["file"],
        )
        if (
            digest(artifact.read_bytes()) != case["archive"]["sha256"]
            or digest(receipt.read_bytes()) != case["receipt"]["sha256"]
        ):
            raise ValueError("Retained native package changed")
        proof = verify(
            artifact,
            native_dir / "capture.zip" if case["label"] != "capture" else None,
            receipt=receipt,
        )
        if proof != case["verification"]:
            raise ValueError("Native replay summary changed")
        proofs.append(
            {
                "case": case["label"],
                "rows": proof["sql_rows_checked"],
                "physical_files_sha256_checked": proof["physical_files_sha256_checked"],
            }
        )
    historical = ROOT / "evidence/native"
    historical_index = json.loads((historical / "index.json").read_bytes())
    archived_root = ROOT / "evidence/methods" / historical_index["method"]["id"]
    if (
        json.loads((archived_root / "snapshot.json").read_bytes())["method"]
        != historical_index["method"]
    ):
        raise ValueError("Historical source snapshot differs")
    historical_proofs = []
    for case in historical_index["cases"]:
        proof = verify(
            historical / case["archive"]["file"],
            historical / "capture.zip" if case["label"] != "capture" else None,
            method_root=archived_root,
            receipt=historical / case["receipt"]["file"],
        )
        if proof != case["verification"]:
            raise ValueError("Historical native proof changed")
        historical_proofs.append(case["label"])
    lifecycle = json.loads(
        (ROOT / "evidence/lifecycle-portable/qualification.json").read_bytes()
    )
    if lifecycle["method"] != current or {
        case["case"] for case in lifecycle["cases"]
    } != {"user-cancel", "hard-worker-loss", "hard-owner-loss"}:
        raise ValueError("Lifecycle evidence method/cases differ")
    for case in lifecycle["cases"]:
        if (
            case["accepted"] is not False
            or case["container_absent"] is not True
            or case["docker_cli_ended"] is not True
        ):
            raise ValueError("Lifecycle cleanup did not pass")
    fonts = json.loads((ROOT / "web/fonts/manifest.json").read_bytes())
    for item in fonts["files"]:
        if digest((ROOT / "web/fonts" / item["file"]).read_bytes()) != item["sha256"]:
            raise ValueError("Bundled font/licence bytes differ")
    images = sorted((ROOT / "docs/screenshots").glob("*.jpg"))
    if args.require_screenshots and not images:
        raise ValueError("Actual browser captures are required")
    if images:
        capture_manifest = json.loads(
            (ROOT / "docs/screenshots/manifest.json").read_bytes()
        )
        if {item["file"] for item in capture_manifest["images"]} != {
            path.name for path in images
        }:
            raise ValueError("Screenshot inventory differs")
        for item in capture_manifest["images"]:
            raw = (ROOT / "docs/screenshots" / item["file"]).read_bytes()
            if len(raw) != item["bytes"] or digest(raw) != item["sha256"]:
                raise ValueError("Screenshot bytes changed")
    browser_proofs = []
    browser_dir = ROOT / "evidence/browser"
    for label, capture_label, previous in (
        ("capture", None, True),
        ("restore", "capture", True),
        ("portable-capture", None, False),
        ("portable-restore", "portable-capture", False),
        ("missing-wal", "portable-capture", False),
    ):
        if not (browser_dir / (label + ".zip")).exists():
            continue
        proof = verify(
            browser_dir / (label + ".zip"),
            browser_dir / (capture_label + ".zip") if capture_label else None,
            method_root=archived_root if previous else ROOT,
            receipt=browser_dir / (label + "-receipt.json"),
        )
        if proof != json.loads(
            (browser_dir / (label + "-verification.json")).read_bytes()
        ):
            raise ValueError("Actual browser download proof changed")
        browser_proofs.append(
            {"label": label, "job_id": proof["job_id"], "method_id": proof["method_id"]}
        )
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    if args.require_screenshots:
        for image in images:
            if f"docs/screenshots/{image.name})" not in readme:
                raise ValueError("README does not embed capture: " + image.name)
    for path in [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]:
        text = path.read_text(encoding="utf-8")
        if any(
            token in text for token in ("\u00c3\u00a2", "\u00c2\u00b7", "\u00e2\u20ac")
        ):
            raise ValueError("Possible mojibake in " + str(path))
        for link in re.findall(r"\]\(([^)]+)\)", text):
            if "://" in link or link.startswith("#"):
                continue
            target = path.parent / link.split("#", 1)[0]
            if not target.exists():
                raise ValueError("Broken documentation link: " + str(target))
    hosted_members = 0
    for listing in sorted((ROOT / "evidence/ci").glob("*/artifact-members.json")):
        for artifact in json.loads(listing.read_bytes())["artifacts"]:
            folder = listing.parent / artifact["artifact_name"]
            expected = {item["file"] for item in artifact["members"]}
            observed = {
                path.relative_to(folder).as_posix()
                for path in folder.rglob("*")
                if path.is_file()
            }
            if observed != expected:
                raise ValueError("Retained hosted artifact membership changed")
            for item in artifact["members"]:
                raw = (folder / item["file"]).read_bytes()
                if len(raw) != item["bytes"] or digest(raw) != item["sha256"]:
                    raise ValueError("Retained hosted artifact bytes changed")
                hosted_members += 1
    inventory = {}
    for path in sorted(ROOT.rglob("*")):
        relative = path.relative_to(ROOT)
        if (
            (
                relative.parts[:2] != ("evidence", "ci")
                and any(
                    part
                    in {
                        ".git",
                        ".runtime",
                        ".ruff_cache",
                        "node_modules",
                        "dist",
                        "__pycache__",
                        "data",
                    }
                    for part in relative.parts
                )
            )
            or not path.is_file()
            or relative.as_posix() == "evidence/inventory.json"
        ):
            continue
        raw = path.read_bytes()
        if len(raw) >= 90_000_000:
            raise ValueError("Unbounded publication artifact: " + str(relative))
        inventory[relative.as_posix()] = {"bytes": len(raw), "sha256": digest(raw)}
    result = {
        "schema": "pantry-publication-inventory/v1",
        "checked_at": now(),
        "method": current,
        "native_replay": proofs,
        "historical_native_replay": historical_proofs,
        "actual_browser_downloads": browser_proofs,
        "lifecycle_cases": 3,
        "screenshots": len(images),
        "hosted_artifact_members": hosted_members,
        "files": inventory,
        "scope": "Exact file hashes, independent retained native replay, lifecycle method/case binding, font notices and current documentation links. Test execution and browser actions are recorded separately; inventory creation does not rerun native PostgreSQL or browser actions.",
    }
    (ROOT / "evidence/inventory.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {
                "files": len(inventory),
                "native_cases": len(proofs),
                "screenshots": len(images),
                "hosted_artifact_members": hosted_members,
                "method": current["id"],
            }
        )
    )


if __name__ == "__main__":
    main()
