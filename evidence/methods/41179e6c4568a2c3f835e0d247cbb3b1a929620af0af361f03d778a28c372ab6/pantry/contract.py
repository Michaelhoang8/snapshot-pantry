"""Closed requests and source-bound implementation identity."""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
IMAGE = (
    "postgres@sha256:e7213419f07ddec4185ba84d357ab644cf19c52e7ef95ac59ff37cb6c8e1c763"
)
TARGETS = ("imported_baseline", "before_bulk_delete", "after_bulk_delete")
FAULTS = ("none", "corrupt-backup", "missing-wal", "unreachable-target")
IDENTIFIER = re.compile(r"[a-f0-9]{32}\Z")
METHOD_FILES = (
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
)


class Rejected(ValueError):
    pass


class Conflict(Rejected):
    pass


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    path.write_bytes(canonical(value) + b"\n")


def decode(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise Rejected("Duplicate JSON field: " + key)
            result[key] = value
        return result

    def constant(_):
        raise Rejected("JSON constants must be finite")

    try:
        value = json.loads(
            raw.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant
        )
        canonical(value)
        return value
    except (UnicodeError, RecursionError, json.JSONDecodeError) as error:
        raise Rejected("Invalid UTF-8 JSON") from error


def exact(value, fields):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise Rejected("Provide exactly: " + ", ".join(fields))


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise Rejected("Invalid job identifier")
    return value


def title(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80:
        raise Rejected("Title must contain 1–80 characters")
    if any(
        ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF
        for char in value
    ):
        raise Rejected("Title must contain printable Unicode scalar values")
    return value.strip()


def specification(value):
    if not isinstance(value, dict):
        raise Rejected("Provide a capture or restore specification")
    if value.get("kind") == "capture":
        exact(value, ("kind", "title", "delete_count"))
        if type(value["delete_count"]) is not int or value["delete_count"] not in (
            20,
            100,
            250,
        ):
            raise Rejected("Choose 20, 100 or 250 authored deleted rows")
        return {**value, "title": title(value["title"])}
    if value.get("kind") == "restore":
        exact(value, ("kind", "title", "capture_id", "target", "fault"))
        identifier(value["capture_id"])
        if not isinstance(value["target"], str) or value["target"] not in TARGETS:
            raise Rejected("Choose a recorded named restore point")
        if not isinstance(value["fault"], str) or value["fault"] not in FAULTS:
            raise Rejected("Choose a declared isolated restore fault")
        return {**value, "title": title(value["title"])}
    raise Rejected("Unknown operation kind")


def method():
    files = {name: sha((ROOT / name).read_bytes()) for name in METHOD_FILES}
    return {
        "schema": "pantry-method/v1",
        "id": sha(canonical(files)),
        "files": files,
        "image": IMAGE,
    }
