import csv
import unittest
from datetime import datetime
from pathlib import Path

from jars.build import gaps, page

ROOT = Path(__file__).resolve().parents[1]


class JarTests(unittest.TestCase):
    def test_page_is_current(self):
        self.assertEqual((ROOT / "jars/index.html").read_text(encoding="utf-8"), page())

    def test_every_record_is_on_the_page(self):
        with open(ROOT / "sources/usgs-2026-10.csv", encoding="utf-8", newline="") as file:
            last = max(datetime.fromisoformat(r["time"]) for r in csv.DictReader(file))
        self.assertEqual(len(gaps()), 11489)
        start = datetime.fromisoformat("2026-10-01T00:00:00+00:00")
        self.assertEqual(sum(gaps()), int((last - start).total_seconds()))


if __name__ == "__main__":
    unittest.main()
