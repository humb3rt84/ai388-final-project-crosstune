"""Fictional engineering fixtures, never benchmark queries."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

from scripts import evaluate_retrieval as ev


class MetricsTests(unittest.TestCase):
    def test_ranks_multiple_accepts_and_cutoff(self):
        for rank in (1, 2, 3, 4, 5, 6, None):
            ids = [str(i) for i in range(6)]
            accepted = {"other"} if rank is None else {"other", str(rank-1)}
            out = ev.Outcome("q", ("f",), "EN_cmd_EN_title", "missing", ev.first_rank(ids, accepted))
            self.assertEqual(out.metric("top1"), int(rank == 1))
            self.assertEqual(out.metric("hit5"), int(rank is not None and rank <= 5))
            self.assertEqual(out.metric("mrr"), 0 if rank is None else 1/rank)

    def test_queries_weighted_families_clustered(self):
        clusters = {"a": [1, 1], "b": [0]}
        self.assertEqual(ev.summarize(clusters, 300, 42), (2/3, 0, 1))
        self.assertEqual(ev.summarize({"only": [1, 0]}, 300, 42), (.5, "", ""))

    def test_popularity_not_inferred_from_prediction(self):
        self.assertEqual(ev.stratum(["a"], {}), "missing")
        self.assertEqual(ev.stratum(["a", "b"], {"a": "high"}), "mixed_accepted")


class EvaluationFlow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.catalog = self.write("catalog.csv", "song_id,title,primary_artist,title_language\n"
                                  "a,Moon,Day,en\nb,Moon (remix),Day,en\nc,Luz,Sombra,es\n")
        self.families = self.write("families.csv", "song_id,split_group_id,split\n"
                                   "a,moon,dev\nb,moon,dev\nc,luz,dev\n")
        self.gold = [
            dict(example_id="q1", condition="EN_cmd_EN_title", query_text="Play Moon by Day",
                 accepted_song_ids=["a", "b"], match_policy="generic"),
            dict(example_id="q2", condition="EN_cmd_EN_title", query_text="Play Moon by Day, the remix please",
                 accepted_song_ids=["b"], match_policy="exact_version"),
            dict(example_id="q3", condition="ES_cmd_ES_title", query_text="Pon Lúz de Sombra",
                 accepted_song_ids=["c"]),
        ]
        self.queries = self.jsonl("gold.jsonl", self.gold)

    def write(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def jsonl(self, name, rows):
        return self.write(name, ev.data.jsonl_text(rows))

    def rank(self, name):
        code = ev.main(["lexical", "--queries", str(self.queries), "--catalog", str(self.catalog),
                        "--method", name, "--out", str(self.root / name)])
        self.assertEqual(code, 0)
        return self.root / name / "manifest.json"

    def score(self, *extra, run="exact", scope="smoke"):
        return ev.main(["score", "--catalog", str(self.catalog), "--families", str(self.families),
                        "--gold", str(self.queries), "--scope", scope, "--split", "dev",
                        "--run", str(self.root / run / "manifest.json"), "--bootstrap", "100",
                        "--out", str(self.root / "report"), *extra])

    def test_end_to_end_genuine_lexical_predictions_and_paired_gains(self):
        self.rank("exact")
        other = self.rank("fuzzy")
        self.assertEqual(self.score("--run", str(other), "--baseline", "exact"), 0)
        folder = self.root / "report"
        per = ev.data.read_jsonl(folder / "per_query.jsonl")
        self.assertEqual(len(per), 6)
        lookup = {(r["method"], r["example_id"]): r for r in per}
        self.assertIsNone(lookup["exact", "q2"]["first_accepted_rank"])
        self.assertEqual(lookup["exact", "q2"]["error_category"], "wrong_version_or_family_member")
        self.assertIsNone(lookup["exact", "q3"]["first_accepted_rank"])
        self.assertEqual(lookup["fuzzy", "q3"]["first_accepted_rank"], 1)
        with (folder / "paired_deltas.csv").open() as f:
            rows = list(csv.DictReader(f))
        es = next(r for r in rows if (r["level"], r["metric"]) == ("ES_cmd_ES_title", "top1"))
        self.assertEqual((es["method"], es["n_queries"], es["ci_low"], float(es["estimate"])),
                         ("fuzzy", "1", "", 1.0))
        ElementTree.parse(folder / "condition_top1.svg")
        self.assertEqual(json.loads((folder / "manifest.json").read_text())["scope"], "smoke")
        self.assertEqual(self.score(), 2)  # Never overwrite prior results.

    def test_no_human_confirmation_by_scoring(self):
        self.rank("exact")
        self.assertEqual(self.score(scope="reviewed"), 2)
        self.assertFalse((self.root / "report").exists())

    def test_positive_reviewed_path_and_multiple_relevant_items(self):
        self.rank("exact")
        for q in self.gold:
            q.update(writer_id="fixture-writer", reviewer_id="fixture-reviewer",
                     review_status="approved", source_type="human_authored_declared")
        self.jsonl("gold.jsonl", self.gold)
        self.assertEqual(self.score(scope="reviewed"), 0)
        with (self.root/"report/metrics.csv").open() as f:
            scores = {r["metric"]:float(r["estimate"]) for r in csv.DictReader(f) if r["axis"] == "overall"}
        self.assertEqual(scores["hit5"], 1/3)
        self.assertEqual(scores["recall5"], 1/6)

    def test_cross_family_gold_connects_uncertainty_units_not_relevant_ids(self):
        rows = {i: {"accepted_song_ids": g} for i, g in enumerate((["a"], ["a","b"], ["b","c"], ["d"]))}
        families = {s: {"split_group_id": s.upper()} for s in "abcd"}
        groups = ev.resampling_clusters(rows, families)
        self.assertEqual(groups, {"A": ("A","B","C"), "B": ("A","B","C"), "C": ("A","B","C"), "D": ("D",)})
        self.assertIsNone(ev.first_rank(["c"], rows[0]["accepted_song_ids"]))

    def test_mismatched_prediction_role_or_fictional_run_cannot_be_promoted(self):
        path = self.rank("exact")
        for q in self.gold:
            q.update(writer_id="fixture-writer", reviewer_id="fixture-reviewer",
                     review_status="approved", source_type="human_authored_declared")
        self.jsonl("gold.jsonl", self.gold)
        original = json.loads(path.read_text())
        for changes in ({"role": "test"}, {"data_kind":"fictional_fixture"}):
            path.write_text(json.dumps(original | changes))
            self.assertEqual(self.score(scope="reviewed"), 2)

    def test_declared_target_and_family_must_match_reviewed_ids(self):
        self.rank("exact")
        for field, wrong in (("song_id","c"), ("split_group_id","luz")):
            self.gold[1][field] = wrong
            self.jsonl("gold.jsonl", self.gold)
            self.assertEqual(self.score(), 2)
            del self.gold[1][field]

    def test_specific_version_never_accepts_siblings_by_default(self):
        self.rank("exact")
        self.gold[1]["accepted_song_ids"] = ["a", "b"]
        self.jsonl("gold.jsonl", self.gold)
        self.assertEqual(self.score(), 2)

    def test_stale_hash_and_unknown_gold_rejected(self):
        self.rank("exact")
        self.gold[1]["accepted_song_ids"] = ["z"]
        self.jsonl("gold.jsonl", self.gold)
        self.assertEqual(self.score(), 2)
        self.gold[1]["accepted_song_ids"] = ["b"]
        self.gold[0]["query_text"] += " please"
        self.jsonl("gold.jsonl", self.gold)
        self.assertEqual(self.score(), 2)

    def test_family_leakage_including_unselected_sibling(self):
        self.rank("exact")
        self.write("families.csv", self.families.read_text().replace("a,moon,dev", "a,moon,train"))
        self.assertEqual(self.score(), 2)

    def test_method_must_use_same_catalog_and_same_predictions(self):
        manifest_path = self.rank("exact")
        original = self.catalog.read_text()
        self.write("catalog.csv", original.replace("Sombra", "Other"))
        self.assertEqual(self.score(), 2)
        self.write("catalog.csv", original)
        path = manifest_path.parent / "predictions.jsonl"
        path.write_text(path.read_text() + "\n")
        self.assertEqual(self.score(), 2)

    def test_malformed_and_unknown_rankings_not_silently_truncated(self):
        path = self.rank("exact")
        predictions = path.parent / "predictions.jsonl"
        good = ev.data.read_jsonl(predictions)
        for rows in (good[:-1], [*good, good[0]],
                     [dict(good[0], ranked_song_ids=["a", "a"]), *good[1:]],
                     [dict(good[0], ranked_song_ids=["z"]), *good[1:]]):
            predictions.write_text(ev.data.jsonl_text(rows))
            manifest = json.loads(path.read_text())
            manifest["predictions_sha256"] = ev.sha(predictions)
            path.write_text(json.dumps(manifest))
            self.assertEqual(self.score(), 2)
