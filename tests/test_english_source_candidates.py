import csv
import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path

from scripts.retrieval_baselines import normalize


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PACKET = DATA / "english-source-candidates-2026-11-24"
PROPOSAL = ROOT / "reports/propuesta-800-listenbrainz-2026-11-22"
REQUESTS = "english-source-candidates.jsonl"
SHEET = "english-source-review.csv"


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


class EnglishSourceCandidateTests(unittest.TestCase):
    def test_manifest_covers_the_distributed_drafts_and_generator(self):
        manifest = json.loads((PACKET / "provenance.json").read_bytes())
        self.assertEqual(manifest["status"], "proposal_only")
        self.assertEqual(manifest["source_role_approved"], 0)
        self.assertEqual(set(manifest["output_sha256"]), {SHEET, REQUESTS})
        for name, sha in manifest["output_sha256"].items():
            self.assertEqual(hashlib.sha256((PACKET / name).read_bytes()).hexdigest(), sha)
        script = ROOT / "scripts/build_english_source_candidates.py"
        self.assertEqual(hashlib.sha256(script.read_bytes()).hexdigest(), manifest["build_script_sha256"])

    def test_synthetic_queries_round_trip_without_role_or_gold_labels(self):
        pairs = read_csv(PACKET / SHEET)
        with (PACKET / REQUESTS).open(encoding="utf-8") as stream:
            requests = [json.loads(line) for line in stream]
        self.assertEqual(len(pairs), 25)
        self.assertEqual(len({p["artist"] for p in pairs}), 13)
        self.assertEqual(len(requests), 50)
        self.assertEqual(len({normalize(r["query_text"]) for r in requests}), 50)
        self.assertEqual(Counter(r["variant"] for r in requests), {
            "full_title_and_artist": 25, "full_title_without_artist": 20, "partial_title_and_artist": 5,
        })
        self.assertCountEqual(
            [(r["example_id"], r["query_text"], r["intended_song_id"]) for r in requests],
            [(p[f"{kind}_example_id"], p[f"{kind}_query"], p["intended_song_id"])
             for p in pairs for kind in ("full", "alternate")],
        )
        self.assertEqual(len({r["example_id"] for r in requests}), 50)
        for r in requests:
            self.assertEqual(r["condition_proposed"], "EN_cmd_EN_title")
            self.assertEqual(r["source_type"], "synthetic_template")
            self.assertFalse(r["is_real_asr_output"])
            self.assertIsNone(r["role"])
            self.assertEqual((r["accepted_ids_status"], r["review_status"]), ("pending", "pending"))
            self.assertNotIn("accepted_song_ids", r)

    def test_intended_recordings_and_protected_ids(self):
        pairs = read_csv(PACKET / SHEET)
        targets = {p["intended_song_id"] for p in pairs}
        catalog = {p["song_id"]: p for p in read_csv(PROPOSAL / "popularidad_800_sin_vacios.csv")}
        protected = {
            r["song_id"]
            for directory in ("english-title-requests-2026-11-22", "paired-spanish-requests-2026-11-17")
            for r in read_csv(DATA / directory / "catalog_selection.csv")
        }
        for reviewer in ("humberto", "ashka"):
            protected.update(r["song_id"] for r in read_csv(DATA / "pilot-review-v1" / f"{reviewer}.csv"))
        protected.update(r["intended_song_id"] for r in read_csv(
            DATA / "target-request-candidates-2026-11-22/pares-para-revision.csv"))
        protected.update(r[key] for r in read_csv(PROPOSAL / "manual-review-queue.csv")
                         for key in ("removed_song_id", "proposed_song_id"))
        self.assertEqual(len(targets), 25)
        self.assertTrue(targets.isdisjoint(protected))
        self.assertEqual(Counter(p["prior_metadata_review"] for p in pairs), {"approved": 5, "pending": 20})
        for p in pairs:
            c = catalog[p["intended_song_id"]]
            self.assertEqual((p["title"], p["artist"], p["recording_mbid"]),
                             (c["title"], c["primary_artist"], c["recording_mbid"]))
            self.assertEqual(c["row_origin"], "retained")
            if p["related_proposal_ids_to_check"]:
                neighbors = set(p["related_proposal_ids_to_check"].split(";"))
                self.assertTrue(neighbors <= catalog.keys())
                self.assertTrue(neighbors.isdisjoint(protected | targets))
            for field in ("reviewed_title_language", "reviewed_family_id", "acceptable_ids_full",
                          "acceptable_ids_alternate", "source_role_decision", "role_reviewer"):
                self.assertEqual(p[field], "")
