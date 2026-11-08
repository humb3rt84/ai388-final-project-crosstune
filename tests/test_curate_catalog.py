"""Tests for honest AI label provenance and conservative title-family proposals."""

import argparse
import copy
import json
import tempfile
import unittest
from pathlib import Path

import curate_catalog as curation
import audit_catalog as audit
import prepare_data as data
from test_prepare_data import fixture_catalog, fixture_collection, fixture_build


class ProposalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.catalog, _ = fixture_catalog(per_language=2)
        self.catalog_path = self.root / "catalog.csv"
        self.catalog_path.write_text(data.csv_text(self.catalog, data.CATALOG_FIELDS), encoding="utf-8")
        self.proposal_path = self.root / "proposals.json"
        self.proposals = {
            "artifact_type": "ai_title_language_proposals",
            "source_catalog_sha256": data.digest(self.catalog_path.read_bytes()),
            "n_source_rows": 4, "labeler_type": "AI_assistant", "human_review_status": "pending",
            "legend": curation.PROPOSAL_LEGEND,
            "blocks": [{"first_row": 1, "last_row": 4, "labels": "E E S U"}],
            "row_notes": {"4": "Ambiguous title; fixture only."},
        }

    def load(self):
        self.proposal_path.write_text(data.json_text(self.proposals), encoding="utf-8")
        return curation.load_proposals(self.proposal_path, self.catalog_path, self.catalog)

    def test_explicit_labels_and_ai_provenance(self):
        result = self.load()
        self.assertEqual(len(result), 4)
        self.assertEqual(result[self.catalog[-1]["song_id"]]["title_language_ai"], "unknown")
        self.assertTrue(all(row["language_labeler"] == "AI_assistant_not_human" for row in result.values()))
        self.assertTrue(all("reviewer_id" not in row for row in result.values()))

    def test_wrong_catalog_hash_rejected(self):
        self.proposals["source_catalog_sha256"] = "wrong"
        with self.assertRaisesRegex(data.DataError, "exact source"):
            self.load()

    def test_missing_label_rejected(self):
        self.proposals["blocks"][0]["labels"] = "E E S"
        with self.assertRaises(data.DataError):
            self.load()

    def test_overlapping_blocks_rejected(self):
        self.proposals["blocks"].append({"first_row": 4, "last_row": 4, "labels": "S"})
        with self.assertRaisesRegex(data.DataError, "Duplicate"):
            self.load()

    def test_wrong_labeler_cannot_masquerade_as_human(self):
        self.proposals["labeler_type"] = "human"
        with self.assertRaisesRegex(data.DataError, "AI provenance"):
            self.load()

    def test_invalid_notes_reference_rejected(self):
        self.proposals["row_notes"]["99"] = "not in source"
        with self.assertRaises(data.DataError):
            self.load()


class FamilyTests(unittest.TestCase):
    def setUp(self):
        self.base = fixture_catalog()[0][0]
        self.base["title"] = "A Song"

    def test_versions_grouped_but_original_titles_unchanged(self):
        variants = [
            "A Song (Live)", "A Song (Club Remix)", "A Song (en vivo)",
            "A Song (Taylor's version) (remix)", "A Song [nightcore]",
        ]
        for title in variants:
            with self.subTest(title=title):
                row = {**self.base, "title": title}
                before = copy.deepcopy(row)
                self.assertEqual(curation.family_suggestion(row), curation.family_suggestion(self.base))
                self.assertEqual(row, before)

    def test_translation_subtitle_not_stripped(self):
        translated = {**self.base, "title": "A Song (Una cancion)"}
        self.assertNotEqual(curation.family_suggestion(translated), curation.family_suggestion(self.base))

    def test_artist_identity_part_of_family(self):
        other = fixture_catalog()[0][1]
        other["title"] = self.base["title"]
        self.assertNotEqual(curation.family_suggestion(other), curation.family_suggestion(self.base))


class EvidenceJoinTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.collection = self.root / "collection"
        self.catalog, _ = fixture_collection(self.collection, approved=False)
        self.evidence = []
        self.associations = []
        for index, row in enumerate(self.catalog, 1):
            evidence_id = f"EV-fixture-{index}"
            self.evidence.append({
                "evidence_id": evidence_id, "apple_artist_id": index,
                "title": row["title"], "track_url": f"https://music.apple.com/us/album/fixture/1?i={index}",
                "request_url": f"https://itunes.apple.com/lookup?id={index}",
                "response_sha256": "fixture-only-not-real-source",
                "retrieved_at_utc": "2026-11-08T00:00:00+00:00",
                "release_date_utc": "2020-01-01T00:00:00+00:00",
            })
            self.associations.append({
                **row, "association_status": audit.CORROBORATED,
                "eligibility_status": "metadata_candidate", "apple_artist_id": str(index),
                "apple_title": row["title"], "apple_artist": row["primary_artist"],
                "apple_track_url": self.evidence[-1]["track_url"],
                "evidence_ids_json": json.dumps([evidence_id]),
            })
        self.audit_path = self.root / "audit"

    def save_audit(self):
        data.save_bundle(self.audit_path, {
            "association_audit.csv": data.csv_text(self.associations, audit.AUDIT_FIELDS),
            "evidence.jsonl": data.jsonl_text(self.evidence),
        }, {
            "artifact_type": "association_audit",
            "catalog_sha256": data.digest((self.collection / "catalog_candidates.csv").read_bytes()),
            "collection_manifest_sha256": data.digest((self.collection / "manifest.json").read_bytes()),
        })

    def test_exact_evidence_join_succeeds(self):
        self.save_audit()
        self.assertEqual(len(data.load_association_audit(self.audit_path, self.collection, self.catalog)), 20)

    def test_unjustified_positive_is_rejected(self):
        self.associations[0]["evidence_ids_json"] = "[]"
        self.save_audit()
        with self.assertRaisesRegex(data.DataError, "positive claim without evidence"):
            data.load_association_audit(self.audit_path, self.collection, self.catalog)

    def test_wrong_version_in_evidence_is_rejected(self):
        self.evidence[0]["title"] += " (Live)"
        self.save_audit()
        with self.assertRaisesRegex(data.DataError, "exact title/version"):
            data.load_association_audit(self.audit_path, self.collection, self.catalog)

    def test_wrong_artist_evidence_is_rejected(self):
        self.evidence[0]["apple_artist_id"] = 99999
        self.save_audit()
        with self.assertRaisesRegex(data.DataError, "exact title/version"):
            data.load_association_audit(self.audit_path, self.collection, self.catalog)

    def test_future_release_evidence_cannot_enter_final_catalog(self):
        self.evidence[0]["release_date_utc"] = "2030-01-01T00:00:00+00:00"
        self.save_audit()
        with self.assertRaisesRegex(data.DataError, "release before the audit snapshot"):
            data.load_association_audit(self.audit_path, self.collection, self.catalog)

    def test_missing_audit_row_is_rejected(self):
        self.associations.pop()
        self.save_audit()
        with self.assertRaisesRegex(data.DataError, "each source song ID"):
            data.load_association_audit(self.audit_path, self.collection, self.catalog)

    def test_build_requires_both_actual_review_and_independent_evidence(self):
        self.save_audit()
        with self.assertRaisesRegex(data.DataError, "approved en titles"):
            fixture_build(self.collection, self.root / "must-not-build", audit=self.audit_path)
        reviews = data.read_csv(self.collection / "catalog_review.csv", data.REVIEW_FIELDS)
        for row in reviews:
            row["review_status"] = "approved"
            row["reviewer_id"] = "TEST-FIXTURE-reviewer"
            row["title_language"] = "en" if "English fixture" in row["title"] else "es"
        review_path = self.root / "separate-reviewed-fixture.csv"
        review_path.write_text(data.csv_text(reviews, data.REVIEW_FIELDS), encoding="utf-8")
        out = self.root / "dataset"
        catalog, _ = fixture_build(self.collection, out, audit=self.audit_path, review=review_path)
        self.assertEqual(len(catalog), 20)
        manifest = data.read_json(out / "manifest.json")
        self.assertIn("catalog_evidence.csv", manifest["files_sha256"])
        self.assertIn("catalog_evidence.jsonl", manifest["files_sha256"])
        self.assertEqual(
            manifest["review_sheet_sha256"], data.digest(review_path.read_bytes()),
        )
        self.assertTrue(all(row["review_status"] == "pending" for row in data.read_csv(
            self.collection / "catalog_review.csv", data.REVIEW_FIELDS,
        )))

    def test_unresolved_association_cannot_satisfy_requested_catalog_size(self):
        self.associations[0]["association_status"] = "not_corroborated"
        self.save_audit()
        reviews = data.read_csv(self.collection / "catalog_review.csv", data.REVIEW_FIELDS)
        for row in reviews:
            row["review_status"] = "approved"
            row["reviewer_id"] = "TEST-FIXTURE-reviewer"
            row["title_language"] = "en" if "English fixture" in row["title"] else "es"
        review_path = self.root / "separate-reviewed-fixture.csv"
        review_path.write_text(data.csv_text(reviews, data.REVIEW_FIELDS), encoding="utf-8")
        with self.assertRaisesRegex(data.DataError, "Need 10 approved en titles, found 9"):
            fixture_build(self.collection, self.root / "dataset", audit=self.audit_path, review=review_path)

    def test_curation_cannot_turn_ai_labels_into_human_approval(self):
        self.associations[0]["eligibility_status"] = "exclude_pending_adjudication"
        self.save_audit()
        proposals = self.root / "proposals.json"
        proposals.write_text(data.json_text({
            "artifact_type": "ai_title_language_proposals",
            "source_catalog_sha256": data.digest((self.collection / "catalog_candidates.csv").read_bytes()),
            "n_source_rows": 20, "labeler_type": "AI_assistant", "human_review_status": "pending",
            "legend": curation.PROPOSAL_LEGEND,
            "blocks": [{"first_row": 1, "last_row": 20, "labels": " ".join(["E"] * 10 + ["S"] * 10)}],
            "row_notes": {},
        }), encoding="utf-8")
        out = self.root / "curated"
        curation.curate(argparse.Namespace(
            collection=self.collection, audit=self.audit_path, title_proposals=proposals, out=out,
        ))
        manifest = data.verify_bundle(out, "curation_review")
        candidates = data.read_csv(out / "research_candidates.csv", ["song_id", "title_language"])
        self.assertEqual(len(candidates), 19)
        self.assertEqual(manifest["status"], "NOT_RESEARCH_READY")
        self.assertEqual(manifest["human_reviews_created"], 0)
        review = data.read_csv(out / "catalog_review.csv", data.REVIEW_FIELDS)
        self.assertEqual(len(review), 20)
        self.assertTrue(all(row["review_status"] == "pending" and row["title_language"] == "unknown"
                            and row["reviewer_id"] == "" for row in review))


if __name__ == "__main__":
    unittest.main()
