import csv
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD_CATALOG = ROOT / "data/curation-v2/catalog_review_ashka_2026-11-12.csv"
NEW_CATALOG = ROOT / "data/curation-v2/catalog_review_ashka_2026-11-18.csv"
OLD_PILOT = ROOT / "data/pilot-review-v1/ashka.csv"
NEW_PILOT = ROOT / "data/pilot-review-followup-2026-11-18/ashka.csv"

DECISIONS = {
    "CT-a39a2046180573771a0addcb": ("pending", "incompatible"),
    "CT-b9b3350635a9cfdea05c0212": ("pending", "incompatible"),
    "CT-237bb5c76f13c7036234a4bc": ("approved", "confirmed"),
    "CT-33bbf19dfc5b4e23ab28fd32": ("pending", "pending"),
    "CT-4f4eb71b349b4bcc7ef2ce23": ("pending", "incompatible"),
}


class AshkaReviewFollowupTests(unittest.TestCase):
    def read_snapshot(self, path):
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            headers = reader.fieldnames
            rows = list(reader)
        self.assertTrue(headers)
        self.assertEqual(len(headers), len(set(headers)))
        self.assertTrue(all(set(row) == set(headers) for row in rows))
        self.assertTrue(all(
            value is not None for row in rows for value in row.values()
        ))
        ids = [row["song_id"] for row in rows]
        self.assertTrue(all(ids))
        self.assertEqual(len(ids), len(set(ids)))
        return headers, {row["song_id"]: row for row in rows}

    def test_catalog_preserves_schema_and_unrelated_data(self):
        old_headers, old = self.read_snapshot(OLD_CATALOG)
        headers, new = self.read_snapshot(NEW_CATALOG)
        self.assertEqual(headers, old_headers)
        self.assertEqual(len(new), 800)
        self.assertEqual(set(new), set(old))

        actual_changes = {
            (song_id, field)
            for song_id in new
            for field in headers
            if new[song_id][field] != old[song_id][field]
        }
        expected_changes = {
            (song_id, "review_notes") for song_id in DECISIONS
        } | {
            (song_id, "review_status")
            for song_id, (status, _) in DECISIONS.items()
            if status == "pending"
        }
        self.assertEqual(actual_changes, expected_changes)
        self.assertEqual(
            Counter(row["review_status"] for row in new.values()),
            {"approved": 31, "rejected": 1, "pending": 768},
        )

    def test_followup_decisions_and_unreviewed_versions(self):
        _, old = self.read_snapshot(OLD_PILOT)
        headers, pilot = self.read_snapshot(NEW_PILOT)
        _, catalog = self.read_snapshot(NEW_CATALOG)
        self.assertEqual(len(pilot), 10)
        self.assertEqual(set(pilot), set(old))
        self.assertIn("version_status", headers)

        for song_id, row in pilot.items():
            with self.subTest(song_id=song_id):
                if song_id in DECISIONS:
                    status, version = DECISIONS[song_id]
                    self.assertEqual(row["review_status"], status)
                    self.assertEqual(row["version_status"], version)
                    self.assertEqual(catalog[song_id]["review_status"], status)
                    self.assertEqual(row["reviewer_id"], "ashka")
                    self.assertEqual(catalog[song_id]["reviewer_id"], "ashka")
                    self.assertNotEqual(
                        row["review_notes"], old[song_id]["review_notes"]
                    )
                else:
                    self.assertEqual(row["version_status"], "")
                    for field, value in old[song_id].items():
                        self.assertEqual(row[field], value)

                for field in ("title", "primary_artist", "title_language",
                              "split_group_id"):
                    self.assertEqual(row[field], old[song_id][field])

    def test_all_historical_pilot_notes_are_preserved(self):
        _, historical = self.read_snapshot(OLD_PILOT)
        for path in (NEW_PILOT, NEW_CATALOG):
            _, current = self.read_snapshot(path)
            for song_id, row in historical.items():
                with self.subTest(snapshot=path.name, song_id=song_id):
                    self.assertTrue(row["review_notes"].strip())
                    self.assertIn(
                        row["review_notes"], current[song_id]["review_notes"]
                    )


if __name__ == "__main__":
    unittest.main()
