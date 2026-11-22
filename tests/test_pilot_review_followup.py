"""Validate the saved guided review without inventing second-reviewer approval."""

import tempfile
import unittest
from collections import Counter
from pathlib import Path

import prepare_data as data
from scripts.reconcile_pilot import reconcile


ROOT = Path(__file__).resolve().parents[1]
FOLLOWUP = ROOT / "data/pilot-review-followup-2026-11-14"
ORIGINAL = ROOT / "data/pilot-review-v1/humberto.csv"
LATEST_ASHKA = ROOT / "data/curation-v2/catalog_review_ashka_2026-11-12.csv"
CONFIRMED_IDS = {
    "CT-6e3a10ff5fb530ad22986e81",  # HOY COBRE - Bad Bunny
    "CT-dc09fa4a4d9192717f1767e7",  # Grenade - Bruno Mars
    "CT-b71e4450ddce99fabac4a4da",  # Vida de rico - Camilo
    "CT-377dce0c03674d3cf7f1469a",  # La noche - Juanes
    "CT-0d202e4a3aa5affc7796373e",  # Aunque Estes Con El - Luis Fonsi
}


class PilotReviewFollowupTests(unittest.TestCase):
    def setUp(self):
        self.original = data.read_csv(ORIGINAL, data.REVIEW_FIELDS)
        self.followup = data.read_csv(
            FOLLOWUP / "humberto.csv", data.REVIEW_FIELDS + ["version_status"],
        )

    def test_original_identity_votes_and_source_links_are_preserved(self):
        original = {row["song_id"]: row for row in self.original}
        self.assertEqual(len(self.followup), 10)
        self.assertEqual({row["song_id"] for row in self.followup}, set(original))
        for row in self.followup:
            with self.subTest(song_id=row["song_id"]):
                for field, value in original[row["song_id"]].items():
                    if field != "review_notes":
                        self.assertEqual(row[field], value, field)
                self.assertTrue(row["review_notes"].strip())
                self.assertNotIn("no human review has occurred", row["review_notes"])

    def test_guided_decisions_and_observations_remain_distinct(self):
        self.assertEqual(
            Counter(row["version_status"] for row in self.followup),
            {"confirmed": 5, "pending": 5},
        )
        self.assertEqual(
            {row["song_id"] for row in self.followup if row["version_status"] == "confirmed"},
            CONFIRMED_IDS,
        )
        rows = {row["song_id"]: row for row in self.followup}
        self.assertIn("final response", rows["CT-377dce0c03674d3cf7f1469a"]["review_notes"])
        self.assertIn("2:56", rows["CT-377dce0c03674d3cf7f1469a"]["review_notes"])
        self.assertIn("3:05", rows["CT-b71e4450ddce99fabac4a4da"]["review_notes"])
        self.assertIn("3:39", rows["CT-237bb5c76f13c7036234a4bc"]["review_notes"])
        self.assertEqual(rows["CT-237bb5c76f13c7036234a4bc"]["version_status"], "pending")
        self.assertIn("concert bootleg", rows["CT-4f4eb71b349b4bcc7ef2ce23"]["review_notes"])
        self.assertTrue(all(row["review_status"] == "approved" for row in self.followup))

    def test_automated_evidence_is_traceable_and_not_human_gold(self):
        manifest = data.verify_bundle(FOLLOWUP / "source-evidence", "pilot_source_comparison")
        self.assertFalse(manifest["human_decisions_in_this_bundle"])
        self.assertEqual(manifest["original_pilot_sha256"], data.digest(ORIGINAL.read_bytes()))
        comparisons = data.read_jsonl(FOLLOWUP / "source-evidence/comparison.jsonl")
        self.assertEqual(len(comparisons), 10)
        self.assertEqual(manifest["n_records"], len(comparisons))
        original = {row["song_id"]: row for row in self.original}
        self.assertEqual({row["song_id"] for row in comparisons}, set(original))
        for comparison in comparisons:
            with self.subTest(song_id=comparison["song_id"]):
                row = original[comparison["song_id"]]
                self.assertEqual(comparison["musicbrainz"]["url"], row["metadata_source_url"])
                self.assertEqual(comparison["apple"]["url"], row["apple_track_url"])
                self.assertIn("NOT a human decision", comparison["analysis_provenance"])
                self.assertNotIn("version_status", comparison)
                for provenance in (
                    comparison["musicbrainz"]["request"], comparison["apple"],
                ):
                    self.assertTrue(provenance["retrieved_at_utc"])
                    self.assertRegex(provenance["response_sha256"], r"^[0-9a-f]{64}$")

    def test_latest_peer_snapshot_does_not_bypass_joint_confirmation(self):
        catalog = ROOT / "data/curation-v2/catalog_review.csv"
        old_ashka_path = ROOT / "data/pilot-review-v1/ashka.csv"
        old_ashka = data.read_csv(old_ashka_path, data.REVIEW_FIELDS)
        latest = data.read_csv(LATEST_ASHKA, data.REVIEW_FIELDS)
        ids = {row["song_id"] for row in self.followup}
        latest_pilot = [row for row in latest if row["song_id"] in ids]
        self.assertEqual(len(latest_pilot), 10)
        old_notes = {row["song_id"]: row["review_notes"] for row in old_ashka}
        self.assertTrue(all(row["review_notes"] == old_notes[row["song_id"]] for row in latest_pilot))
        protected = [ORIGINAL, old_ashka_path, LATEST_ASHKA, FOLLOWUP / "humberto.csv", catalog]
        before = {path: path.read_bytes() for path in protected}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            peer_path = root / "latest-peer-pilot.csv"
            peer_path.write_text(
                data.csv_text(latest_pilot, list(latest_pilot[0])), encoding="utf-8",
            )
            report = reconcile(catalog, peer_path, FOLLOWUP / "humberto.csv", root / "run")
            self.assertEqual(report["status_counts"], {
                "provisional_pilot_pass": 0,
                "hold_for_adjudication": 10,
                "not_human_reviewed_in_pilot": 790,
            })
            self.assertEqual(report["review_flags"]["ashka_version_status_missing"], 10)
            self.assertEqual(report["review_flags"]["humberto_version_status_pending"], 5)
            self.assertNotIn("humberto_note_not_updated", report["review_flags"])
            data.verify_bundle(root / "run", "pilot_reconciliation")
        self.assertEqual(before, {path: path.read_bytes() for path in protected})


if __name__ == "__main__":
    unittest.main()
