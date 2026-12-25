"""Pack the page and the earthquake times into one file that opens anywhere. python -m jars.build"""

import base64
import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent


def gaps():
    with open(HERE.parent / "sources/usgs-2026-10.csv", encoding="utf-8", newline="") as file:
        start = datetime(2026, 10, 1, tzinfo=timezone.utc)
        seconds = sorted(int((datetime.fromisoformat(r["time"]) - start).total_seconds()) for r in csv.DictReader(file))
    return [b - a for a, b in zip([0, *seconds], seconds)]


def page():
    read = lambda name: (HERE / name).read_text(encoding="utf-8")  # noqa: E731
    font = lambda name: base64.b64encode((HERE / "page" / name).read_bytes()).decode()  # noqa: E731
    code = re.sub(r"^import .*\n", "", read("rules.js") + read("page/page.js"), flags=re.M)
    code = re.sub(r"^export ", "", code, flags=re.M)
    out = read("page/source.html")
    parts = {"@@SHOW@@": font("Caprasimo.woff2"), "@@TEXT@@": font("Mulish.woff2"), "@@DATA@@": json.dumps(gaps(), separators=(",", ":")), "@@CODE@@": code}
    for key, value in parts.items():
        out = out.replace(key, value)
    return out


if __name__ == "__main__":
    (HERE / "index.html").write_text(page(), encoding="utf-8", newline="\n")
