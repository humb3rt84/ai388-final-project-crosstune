import csv
import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "reports/propuesta-800-listenbrainz-2026-11-22"


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class CompletePopularitySnapshotTests(unittest.TestCase):
    def test_hashes_and_exact_input_snapshots(self):
        manifest = json.loads((BUNDLE / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(set(manifest["files_sha256"]), {
            "popularidad_800_sin_vacios.csv", "sustituciones.csv", "reconsulta.csv",
            "resumen.json", "manual-review-queue.csv", "manual-review-humberto.csv",
        })
        self.assertEqual(manifest["mutable_files"], [])
        self.assertEqual(
            hashlib.sha256((ROOT / "scripts/propose_complete_popularity.py").read_bytes()).hexdigest(),
            manifest["script_sha256"],
        )
        for name, digest in manifest["files_sha256"].items():
            with self.subTest(name=name):
                self.assertEqual(hashlib.sha256((BUNDLE / name).read_bytes()).hexdigest(), digest)
        for path, key in (
            ("data/collection-v1/catalog_candidates.csv", "catalog_sha256"),
            ("data/listenbrainz-popularity-v1/popularity.csv", "base_popularity_sha256"),
        ):
            self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), manifest[key])

    def test_counts_and_ledger_reconcile_with_originals(self):
        rows = read_csv(BUNDLE / "popularidad_800_sin_vacios.csv")
        ledger = read_csv(BUNDLE / "sustituciones.csv")
        rechecks = read_csv(BUNDLE / "reconsulta.csv")
        catalog = {row["song_id"]: row for row in read_csv(ROOT / "data/collection-v1/catalog_candidates.csv")}
        base = {row["song_id"]: row for row in read_csv(ROOT / "data/listenbrainz-popularity-v1/popularity.csv")}
        proposed = {row["song_id"]: row for row in rows}
        missing = {sid for sid, row in base.items() if not row["total_user_count"]}
        self.assertEqual((len(rows), len(proposed), len(catalog), len(base)), (800, 800, 800, 800))
        self.assertEqual(len({row["recording_mbid"] for row in rows}), 800)
        self.assertEqual(Counter(Counter(row["primary_artist_mbid"] for row in rows).values()), {40: 20})
        self.assertTrue(all(row["popularity"].isascii() and row["popularity"].isdecimal() for row in rows))
        self.assertTrue(all(all(value.strip() for value in row.values()) for row in rows))
        self.assertEqual(Counter(row["row_origin"] for row in rows), {"retained": 548, "proposed_replacement": 252})
        self.assertEqual(len(ledger), 252)
        self.assertEqual({row["removed_song_id"] for row in ledger}, missing)
        self.assertEqual(len({row["removed_song_id"] for row in ledger}), 252)
        self.assertEqual({row["proposed_song_id"] for row in ledger}, set(proposed) - set(catalog))
        self.assertEqual(len({row["proposed_song_id"] for row in ledger}), 252)
        self.assertEqual({row["song_id"] for row in rechecks}, missing)
        self.assertEqual(len(rechecks), 252)
        self.assertTrue(all(row["check_status"] == "returned_null" for row in rechecks))
        for item in rechecks:
            self.assertEqual(item["recording_mbid"], base[item["song_id"]]["recording_mbid"])
        for sid in set(catalog) - missing:
            row, original = proposed[sid], base[sid]
            self.assertEqual(row["popularity"], original["total_user_count"])
            for key in ("recording_mbid", "retrieved_at_utc", "response_sha256"):
                self.assertEqual(row[key], original[key])
            for key in ("title", "primary_artist", "primary_artist_mbid"):
                self.assertEqual(row[key], catalog[sid][key])
        for item in ledger:
            row = proposed[item["proposed_song_id"]]
            old = catalog[item["removed_song_id"]]
            self.assertEqual(item["removed_title"], old["title"])
            self.assertEqual(item["primary_artist"], old["primary_artist"])
            self.assertEqual(item["removed_recording_mbid"], base[item["removed_song_id"]]["recording_mbid"])
            self.assertEqual(row["primary_artist_mbid"], old["primary_artist_mbid"])
            self.assertEqual(row["recording_mbid"], item["proposed_recording_mbid"])
            self.assertEqual(row["title"], item["proposed_title"])
            self.assertEqual(row["popularity"], item["popularity"])
            self.assertEqual(item["review_status"], "pending")

    def test_manual_queue_is_pending_and_matches_ledger(self):
        queue = read_csv(BUNDLE / "manual-review-queue.csv")
        ledger = {row["removed_song_id"]: row for row in read_csv(BUNDLE / "sustituciones.csv")}
        self.assertEqual(len(queue), 15)
        self.assertEqual(len({row["removed_song_id"] for row in queue}), 15)
        self.assertEqual(sum(row["removed_was_pilot"] == "yes" for row in queue), 3)
        for row in queue:
            original = ledger[row["removed_song_id"]]
            for key in ("primary_artist", "removed_title", "removed_was_pilot",
                        "proposed_song_id", "proposed_title", "proposed_recording_mbid"):
                self.assertEqual(row[key], original[key])
            for key in ("title_language", "identity_decision", "eligibility_decision", "reviewer", "notes"):
                self.assertEqual(row[key], "")

    def test_recorded_reviews_belong_to_queue(self):
        queue = {row["removed_song_id"]: row for row in read_csv(BUNDLE / "manual-review-queue.csv")}
        decisions = read_csv(BUNDLE / "manual-review-humberto.csv")
        self.assertEqual(len({row["removed_song_id"] for row in decisions}), len(decisions))
        for row in decisions:
            self.assertIn(row["removed_song_id"], queue)
            self.assertEqual(row["proposed_song_id"], queue[row["removed_song_id"]]["proposed_song_id"])
            self.assertIn(row["title_language"], ("en", "es", "en_es", "other", "pending"))
            self.assertIn(row["identity_decision"], ("verified", "mismatch", "pending"))
            self.assertIn(row["eligibility_decision"], ("approved", "rejected", "pending"))
            self.assertEqual(row["reviewer"], "humberto")
            self.assertEqual(row["review_method"], "user_review_in_chat")
            self.assertTrue(row["review_date"])


if __name__ == "__main__":
    unittest.main()
