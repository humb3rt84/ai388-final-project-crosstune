import csv
import hashlib
import json
import unittest
from pathlib import Path

from scripts.verify_synthetic_closeout import outcomes, verify


ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / "reports/dev30-closeout-2026-11-26"


def rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


class CloseoutEvidenceTests(unittest.TestCase):
    def test_partial_coverage_of_two_accepted_ids(self):
        self.assertEqual(outcomes(["other", "extended"], {"standard", "extended"}), (0, 1, 0.5))
        self.assertEqual(outcomes([], {"standard", "extended"}), (0, 0, 0.0))

    def test_published_synthetic_rates_recompute_from_all_runs(self):
        saved = ROOT / "reports/synthetic-evaluation-v1/verified-set-recall.csv"
        self.assertEqual([{k: str(v) for k, v in row.items()} for row in verify(ROOT)], rows(saved))

    def test_pilot_audit_reconciles_with_saved_rankings(self):
        manifest = json.loads((DEV / "results/run.json").read_bytes())
        individual = rows(DEV / "results/per-request.csv")
        for path in (DEV / "results").iterdir():
            if path.name != "run.json":
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                                 manifest["outputs_sha256"][path.name], path.name)
        for r in rows(DEV / "results/metrics.csv"):
            subset = [p for p in individual if p["method"] == r["method"]
                      and (r["condition"] == "overall" or p["condition"] == r["condition"])]
            hit5 = sum(bool(p["target_rank"]) and int(p["target_rank"]) <= 5 for p in subset)
            self.assertEqual((len(subset), sum(p["target_rank"] == "1" for p in subset), hit5),
                             tuple(int(r[k]) for k in ("n", "first", "within_5")), (r["method"], r["condition"]))
        exact = {r["example_id"]: (r["target_id"], r["first_id"]) for r in individual if r["method"] == "exact"}
        ablation = rows(DEV / "accent-ablation.csv")
        self.assertEqual({r["example_id"]: (r["target_id"], r["exact_first"]) for r in ablation}, exact)
        self.assertTrue(all(r["fold_only_first"] == r["target_id"] for r in ablation))
