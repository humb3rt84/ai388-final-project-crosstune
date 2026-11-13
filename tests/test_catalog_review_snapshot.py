import csv
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WARNING_IDS = (
    "CT-33bbf19dfc5b4e23ab28fd32",  # Hometown Glory (High Contrast remix)
    "CT-b9b3350635a9cfdea05c0212",  # intro (end of the world)
    "CT-a39a2046180573771a0addcb",  # Aunque estés con él
)


def review_notes(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return {row["song_id"]: row["review_notes"] for row in csv.DictReader(file)}


class CatalogReviewSnapshotTests(unittest.TestCase):
    def test_dated_snapshots_preserve_historical_version_warnings(self):
        snapshots = sorted((ROOT / "data/curation-v2").glob("catalog_review_*.csv"))
        self.assertTrue(snapshots, "Expected a dated catalog review snapshot")
        historical = review_notes(ROOT / "data/pilot-review-v1/ashka.csv")

        for snapshot in snapshots:
            notes = review_notes(snapshot)
            for song_id in WARNING_IDS:
                with self.subTest(snapshot=snapshot.name, song_id=song_id):
                    self.assertTrue(historical[song_id].strip())
                    self.assertIn(historical[song_id], notes.get(song_id, ""))
