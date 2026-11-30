"""Exact frozen USGS CSV; authored working-copy changes remain separate."""

import csv
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from io import StringIO
import json
from pathlib import Path

from .contract import ROOT, Rejected, canonical, sha

FIELDS = (
    "time",
    "latitude",
    "longitude",
    "depth",
    "mag",
    "magType",
    "nst",
    "gap",
    "dmin",
    "rms",
    "net",
    "id",
    "updated",
    "place",
    "type",
    "horizontalError",
    "depthError",
    "magError",
    "magNst",
    "status",
    "locationSource",
    "magSource",
)
NUMBERS = (
    "latitude",
    "longitude",
    "depth",
    "mag",
    "nst",
    "gap",
    "dmin",
    "rms",
    "horizontalError",
    "depthError",
    "magError",
    "magNst",
)


class Catalog:
    def __init__(self, directory=None):
        self.directory = Path(directory or ROOT / "sources")
        self.manifest_raw = (self.directory / "manifest.json").read_bytes()
        self.manifest = json.loads(self.manifest_raw)
        self.raw = (self.directory / "usgs-2026-10.csv").read_bytes()
        if (
            len(self.raw) > 8_000_000
            or len(self.raw) != self.manifest["csv"]["bytes"]
            or sha(self.raw) != self.manifest["csv"]["sha256"]
        ):
            raise Rejected("Frozen source CSV bytes differ from the manifest")
        self.source_id = sha(self.manifest_raw)
        reader = csv.DictReader(StringIO(self.raw.decode("utf-8"), newline=""))
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise Rejected("Publisher CSV field inventory differs")
        self.rows, self.by_id = [], {}
        start, end = (
            datetime(2026, 10, 1, tzinfo=timezone.utc),
            datetime(2026, 11, 1, tzinfo=timezone.utc),
        )
        previous = start
        for row in reader:
            if set(row) != set(FIELDS) or any(
                not isinstance(value, str) or len(value) > 1024 or "\0" in value
                for value in row.values()
            ):
                raise Rejected("Malformed or oversized source field")
            if row["id"] in self.by_id or not row["id"] or not row["id"].isascii():
                raise Rejected("Duplicate or invalid catalog ID")
            stamp = datetime.fromisoformat(row["time"].replace("Z", "+00:00"))
            updated = datetime.fromisoformat(row["updated"].replace("Z", "+00:00"))
            if (
                stamp.utcoffset() != timezone.utc.utcoffset(stamp)
                or updated.utcoffset() != timezone.utc.utcoffset(updated)
                or not start <= stamp < end
                or stamp < previous
            ):
                raise Rejected(
                    "Source occurrence is outside the ordered half-open UTC cohort"
                )
            previous = stamp
            for key in NUMBERS:
                if row[key] == "":
                    continue
                try:
                    if not Decimal(row[key]).is_finite():
                        raise Rejected("Non-finite source numeric field")
                except InvalidOperation as error:
                    raise Rejected("Invalid source numeric lexeme") from error
            if (
                not row["latitude"]
                or not row["longitude"]
                or not -90 <= Decimal(row["latitude"]) <= 90
                or not -180 <= Decimal(row["longitude"]) <= 180
            ):
                raise Rejected("Invalid source coordinates")
            self.rows.append(row)
            self.by_id[row["id"]] = row
        if len(self.rows) != self.manifest["rows"] or not 0 < len(self.rows) <= 20_000:
            raise Rejected("Source count differs from frozen acquisition")
        self.identifiers = sorted(self.by_id)

    def unchanged(self):
        if (self.directory / "manifest.json").read_bytes() != self.manifest_raw or (
            self.directory / "usgs-2026-10.csv"
        ).read_bytes() != self.raw:
            raise Rejected("Publisher input changed; restart with the accepted source")

    def materialize(self, directory):
        (directory / "source.csv").write_bytes(self.raw)
        (directory / "source-manifest.json").write_bytes(self.manifest_raw)
        with (directory / "rows.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("event_id", "source_record"))
            writer.writerows((row["id"], canonical(row).decode()) for row in self.rows)

    def expected(self, target, delete_count):
        deleted = (
            set(self.identifiers[:delete_count])
            if target == "after_bulk_delete"
            else set()
        )
        noted = set(self.identifiers[:5]) if target == "before_bulk_delete" else set()
        return [
            {
                "event_id": ident,
                "source_record": self.by_id[ident],
                "local_note": "Authored local review; not a USGS update"
                if ident in noted
                else "",
            }
            for ident in self.identifiers
            if ident not in deleted
        ]
