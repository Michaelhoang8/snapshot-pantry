"""Exact-byte immutable artifact directories; acceptance is a same-volume rename."""

from io import BytesIO
import os
from pathlib import PurePosixPath
import re
import tarfile
import zipfile

from .contract import Rejected, canonical, decode, sha, write_json

MAX_TOTAL = 64_000_000
MEMBER = re.compile(r"[a-zA-Z0-9_.-]{1,100}\Z")


def read_bounded(path, limit=MAX_TOTAL):
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise Rejected("Artifact exceeds its bounded size")
    return raw


def seal(directory, request, report):
    write_json(directory / "request.json", request)
    write_json(directory / "report.json", report)
    files = {}
    total = 0
    for path in sorted(directory.iterdir()):
        if (
            not path.is_file()
            or path.is_symlink()
            or not MEMBER.fullmatch(path.name)
            or path.name == "manifest.json"
        ):
            raise Rejected("Unexpected artifact member")
        raw = read_bounded(path)
        total += len(raw)
        if total > MAX_TOTAL:
            raise Rejected("Artifact package exceeds 64 MB")
        files[path.name] = {"bytes": len(raw), "sha256": sha(raw)}
    manifest = {
        "schema": "pantry-artifact/v1",
        "request_sha256": sha(canonical(request)),
        "source_id": request["source_id"],
        "method_id": request["method"]["id"],
        "files": files,
    }
    write_json(directory / "manifest.json", manifest)
    for path in directory.iterdir():
        with path.open("r+b" if os.name == "nt" else "rb") as stream:
            os.fsync(stream.fileno())
    return sha((directory / "manifest.json").read_bytes())


def load(directory, expected_request=None, expected_manifest=None):
    manifest_raw = read_bounded(directory / "manifest.json", 100_000)
    manifest = decode(manifest_raw)
    if expected_manifest and sha(manifest_raw) != expected_manifest:
        raise Rejected("Accepted artifact manifest changed")
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema") != "pantry-artifact/v1"
        or not isinstance(files, dict)
        or not {"request.json", "report.json"} <= files.keys()
        or not 2 <= len(files) <= 40
    ):
        raise Rejected("Malformed artifact inventory")
    snapshots, total = {"manifest.json": manifest_raw}, 0
    if {path.name for path in directory.iterdir()} != set(files) | {"manifest.json"}:
        raise Rejected("Accepted artifact membership changed")
    for name, entry in files.items():
        if (
            not isinstance(name, str)
            or not MEMBER.fullmatch(name)
            or not isinstance(entry, dict)
            or set(entry) != {"bytes", "sha256"}
            or type(entry["bytes"]) is not int
            or not 0 <= entry["bytes"] <= MAX_TOTAL
        ):
            raise Rejected("Malformed artifact file entry")
        path = directory / name
        if path.is_symlink():
            raise Rejected("Artifact links are not supported")
        raw = read_bounded(path, entry["bytes"])
        total += len(raw)
        if (
            total > MAX_TOTAL
            or len(raw) != entry["bytes"]
            or sha(raw) != entry["sha256"]
        ):
            raise Rejected("Accepted artifact bytes changed: " + name)
        snapshots[name] = raw
    request, report = (
        decode(snapshots["request.json"]),
        decode(snapshots["report.json"]),
    )
    if (
        sha(canonical(request)) != manifest["request_sha256"]
        or request["source_id"] != manifest["source_id"]
        or request["method"]["id"] != manifest["method_id"]
        or report.get("request") != request
    ):
        raise Rejected("Artifact request/report binding differs")
    if expected_request is not None and request != expected_request:
        raise Rejected("Artifact differs from the durable admitted request")
    return report, manifest, snapshots


def bundle(raw, backup_manifest):
    if len(raw) > 30_000_000:
        raise Rejected("Native backup bundle is too large")
    seen, total, found = set(), 0, False
    with tarfile.open(fileobj=BytesIO(raw), mode="r:gz") as archive:
        for member in archive:
            path = PurePosixPath(member.name)
            canonical_name = path.as_posix()
            declared_name = (
                member.name[:-1]
                if member.isdir() and member.name.endswith("/")
                else member.name
            )
            if (
                declared_name != canonical_name
                or canonical_name in seen
                or len(seen) >= 4000
                or path.is_absolute()
                or ".." in path.parts
                or not path.parts
                or path.parts[0] not in ("base", "archive")
                or not (member.isfile() or member.isdir())
            ):
                raise Rejected("Unsafe or unsupported native backup member")
            seen.add(canonical_name)
            total += member.size
            if total > 256_000_000 or member.size > 32_000_000:
                raise Rejected("Native backup exceeds unpacked size bounds")
            if member.name == "base/backup_manifest":
                if archive.extractfile(member).read() != backup_manifest:
                    raise Rejected("Bundle backup manifest differs")
                found = True
    if not found:
        raise Rejected("Native backup manifest is absent")
    return {"members": len(seen), "unpacked_bytes": total, "sha256": sha(raw)}


def archive(snapshots):
    output = BytesIO()
    with zipfile.ZipFile(
        output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as handle:
        for name, raw in sorted(snapshots.items()):
            handle.writestr(name, raw)
    return output.getvalue()
