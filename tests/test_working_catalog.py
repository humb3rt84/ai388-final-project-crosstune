import csv
import io
import json
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from scripts import adaptation_freeze as freeze
from scripts import build_working_catalog as work
from scripts import recording_reservations as reservations


PACKET = work.ROOT / "reports/working-catalog-2026-11-25"
RESTORED = {"CT-37578293bea380363f3cca92", "CT-8985322a465b0495932dbc29", "CT-181a609f966788b892a6b4fe"}


def csv_rows(raw):
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8"), newline="")))


def ledger(eid, role, *ids):
    return {"example_id": eid, "role": role, "accepted_song_ids": json.dumps(ids),
            "normalized_query_sha256": freeze.sha(freeze.normalize(eid).encode())}


class WorkingCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files, cls.ids, cls.holds = work.materialize()
        cls.catalog = freeze.Catalog.read(PACKET / "catalog.csv")

    def test_rebuild_matches_checked_in_files(self):
        self.assertEqual(set(self.files), {"catalog.csv", "omissions.csv", "family-reservations.csv", "manifest.json"})
        for name, raw in self.files.items():
            self.assertEqual(raw, (PACKET / name).read_bytes(), name)
        manifest = json.loads(self.files["manifest.json"])
        for name, digest in manifest["outputs_sha256"].items():
            self.assertEqual(freeze.sha(self.files[name]), digest)
        self.assertEqual(manifest["roles_approved_by_this_build"], 0)

    def test_all_retained_fields_and_null_provenance(self):
        base = work.index(work.load(work.BASE))
        changed = self.catalog.rows
        omitted = csv_rows(self.files["omissions.csv"])
        self.assertEqual(self.ids, set(changed))
        self.assertEqual(len(changed), 795)
        self.assertEqual(changed.keys() - base.keys(), RESTORED)
        self.assertEqual(base.keys() - changed.keys(), {r["song_id"] for r in omitted})
        self.assertEqual(Counter(r["disposition"] for r in omitted), {"exclude_current_scope": 5, "hold_for_evidence": 3})
        self.assertEqual({sid for sid, row in changed.items() if row["popularity"] == ""}, RESTORED)
        self.assertTrue(all(row["review_status"] == "pending" for row in changed.values()))
        for sid in base.keys() & changed.keys():
            self.assertEqual({key: changed[sid][key] for key in base[sid]}, base[sid])
        rechecks = work.index(work.load(work.RECHECK))
        for sid in RESTORED:
            row, evidence = changed[sid], rechecks[sid]
            self.assertEqual(row["popularity_status"], "returned_null")
            for key in ("recording_mbid", "response_sha256", "retrieved_at_utc"):
                self.assertEqual(row[key], evidence[key])

    def test_covers_30_original_dev_requests_without_relabeling(self):
        dev = [r for r in work.load(work.REQUESTS) if r["proposed_role"] == "dev"]
        self.assertEqual(len(dev), 30)
        self.assertEqual(Counter(r["condition"] for r in dev), {k: 10 for k in freeze.CONDITIONS})
        self.assertEqual({s for r in dev for s in json.loads(r["missing_catalog_ids"])}, RESTORED)
        self.assertTrue(all(set(json.loads(r["candidate_answer_ids"])) <= self.ids for r in dev))
        self.assertTrue(all(r["role_approval"] == r["family_approval"] == "pending" for r in dev))

    def test_reservations_check_secondary_answers_and_related_versions(self):
        bruno = {sid for sid, h in self.holds.items() if h["working_policy"] == "reserve_for_evaluation"}
        billie = set(self.holds) - bruno
        self.assertEqual(bruno, {work.BRUNO, "CT-36eb8796c5e5feb01ec950d3", "CT-4249032dfdb015655b586677"})
        self.assertEqual(billie, {work.GAZZO, "CT-0cc7e5e3f545e9c15cb78ab6"})
        neutral = "CT-37578293bea380363f3cca92"
        for sid in bruno:
            for role in (freeze.SOURCE, freeze.TARGET):
                with self.subTest(sid=sid, role=role), self.assertRaisesRegex(ValueError, "reserved against"):
                    work.check_roles([ledger("a", role, neutral, sid)], self.ids, self.holds)
        for sid in billie:
            with self.assertRaisesRegex(ValueError, "reserved against"):
                work.check_roles([ledger("b", "test", sid)], self.ids, self.holds)
        with self.assertRaisesRegex(ValueError, "multiple roles"):
            work.check_roles([ledger("a", "dev", work.BRUNO), ledger("b", "test", "CT-4249032dfdb015655b586677")],
                             self.ids, self.holds)
        self.assertEqual(work.check_roles([ledger("a", freeze.SOURCE, work.GAZZO), ledger("b", "test", work.BRUNO)],
                                          self.ids, self.holds), {"source_train": 1, "test": 1})
        with self.assertRaisesRegex(ValueError, "out-of-catalog"):
            work.check_roles([ledger("x", "dev", next(iter(work.OMIT)))], self.ids, self.holds)
        with self.assertRaisesRegex(ValueError, "unknown role"):
            work.check_roles([ledger("x", work.WITHHELD, work.BRUNO)], self.ids, self.holds)

    def test_existing_directory_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            out = Path(tmp) / "snapshot"
            self.assertEqual(work.main(["--out", str(out)]), 0)
            f = out / "catalog.csv"
            f.write_bytes(b"leave this file alone")
            self.assertEqual(work.main(["--out", str(out)]), 2)
            self.assertEqual(f.read_bytes(), b"leave this file alone")

    def test_text_free_csv_ledger_cli(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            path = Path(tmp) / "probe.csv"
            good = ledger("fixture", freeze.SOURCE, work.GAZZO)
            bad = ledger("fixture", freeze.SOURCE, work.BRUNO)
            for rows, code in [([good], 0), ([bad], 2), ([good, good], 2)]:
                path.write_bytes(work.csv_bytes(rows))
                self.assertEqual(work.main(["--check-assignments", str(path)]), code)

    def test_withdrawn_synthetic_requests_are_history_not_gold(self):
        retired = [r for r in work.load(work.REQUESTS) if r["proposed_role"] == work.WITHHELD]
        self.assertEqual(len(retired), 2)
        for original in retired:
            eid = original["example_id"]
            h = freeze.sha(freeze.normalize(original["query_text"]).encode("utf-8"))
            for role in freeze.ROLES:
                for key, digest in ((eid, "a" * 64), ("renamed-fixture", h)):
                    with self.subTest(role=role, eid=key), self.assertRaisesRegex(ValueError, "withdrawn"):
                        row = ledger(key, role, work.BRUNO) | {"normalized_query_sha256": digest}
                        work.check_roles([row], self.ids, self.holds)
            altered = original | {"candidate_answer_ids": json.dumps(["CT-4249032dfdb015655b586677"])}
            with self.assertRaisesRegex(ValueError, "named recording"):
                work.check_roles([altered], self.ids, self.holds, proposal=True)

    def test_pinned_policy_is_the_recorded_decision_not_a_title_rule(self):
        policy = json.loads(reservations.POLICY.read_bytes())
        self.assertEqual(reservations.POLICY_SHA256, freeze.sha(reservations.POLICY.read_bytes()))
        row, = [r for r in work.load(work.SOURCE) if r["intended_song_id"] == work.BRUNO]
        self.assertEqual(policy["named_recording_id"], row["intended_song_id"])
        self.assertEqual(policy["withdrawn_id_to_normalized_query_sha256"], {
            row[f"{kind}_example_id"]: reservations.fingerprint(row[f"{kind}_query"])
            for kind in ("full", "alternate")
        })
        self.assertEqual(policy["recordings"], {
            sid: self.catalog.rows[sid]["recording_mbid"]
            for sid, h in self.holds.items() if h["named_recording_id"] == work.BRUNO
        })
        fixture = {
            "alias": {"recording_mbid": row["recording_mbid"]},
            "related": {}, "unrelated": {"title": "Just the Way You Are", "primary_artist": "Fixture Band"},
        }
        groups = {"alias": "reviewed-family", "related": "reviewed-family", "unrelated": "another-work"}
        held = reservations.family_members(fixture, groups)
        self.assertEqual(held, {"alias", "related"})
        with self.assertRaisesRegex(ValueError, "reserved against"):
            reservations.check_request("fixture", "1" * 64, "source_train", ("unrelated", "related"), held)
        reservations.check_request("fixture", "1" * 64, "source_train", ("unrelated",), held)

    def test_known_versions_cannot_be_split_into_unrelated_groups(self):
        rows = self.catalog.rows
        groups = {sid: h["family_hint"] for sid, h in self.holds.items()}
        groups[work.BRUNO] = "incorrectly-separated-mix"
        with self.assertRaisesRegex(ValueError, "must share one song family"):
            reservations.family_members({sid: rows[sid] for sid in groups}, groups)
