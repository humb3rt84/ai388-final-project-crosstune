import csv
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BATCH = ROOT / "data/english-title-requests-2026-11-22"


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


class EnglishTitleRequestTests(unittest.TestCase):
    def test_requests_match_the_ten_selected_catalog_songs(self):
        requests = [
            json.loads(line)
            for line in (BATCH / "requests.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        selection = read_csv(BATCH / "catalog_selection.csv")
        selected = {row["example_id"]: row for row in selection}
        catalog = {
            row["song_id"]: row
            for row in read_csv(ROOT / "data/collection-v1/catalog_candidates.csv")
        }

        self.assertEqual(len(requests), 10)
        self.assertEqual(len(selection), 10)
        self.assertEqual(len({row["song_id"] for row in selection}), 10)
        self.assertCountEqual(
            [q["example_id"] for q in requests], list(selected)
        )

        for q in requests:
            with self.subTest(example_id=q["example_id"]):
                song = selected[q["example_id"]]
                self.assertTrue(q["query_text"].strip())
                self.assertEqual(q["condition"], "EN_cmd_EN_title")
                self.assertEqual(q["accepted_song_ids"], [song["song_id"]])
                self.assertIn(song["song_id"], catalog)
                for field in ("title", "primary_artist"):
                    self.assertEqual(song[field], catalog[song["song_id"]][field])
