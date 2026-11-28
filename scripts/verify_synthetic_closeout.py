"""Verify the frozen RQ1/RQ2 scores and compute set Recall@5 from archived rankings."""

import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONDS = ("EN_cmd_EN_title", "EN_cmd_ES_title", "ES_cmd_ES_title")
SEEDS = (13, 37, 73)


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def json_rows(path):
    with path.open(encoding="utf-8", newline="\n") as stream:
        return [json.loads(line) for line in stream]


def indexed(rows, key="example_id"):
    result = {row[key]: row for row in rows}
    check(len(rows) == len(result) and bool(result), f"Empty or duplicate {key}")
    return result


def outcomes(ranked, accepted):
    """Top-1, any-hit@5 and fraction of the full accepted set retrieved at five."""
    at_five = accepted.intersection(ranked[:5])
    return int(bool(ranked) and ranked[0] in accepted), int(bool(at_five)), len(at_five) / len(accepted)


def verify(root):
    data = root / "data/synthetic-evaluation-v1"
    report = root / "reports/synthetic-evaluation-v1"
    export = data / "adaptation-export-v1"
    freeze = data / "evaluation-inputs-v1"
    compare = report / "adaptation-comparison-v1"
    meta = json.loads((freeze / "test-role-freeze-v1.json").read_bytes())
    gold = indexed(json_rows(freeze / "gold.jsonl"))
    prompts = indexed(json_rows(freeze / "blind-prompts.jsonl"))
    raw = indexed([row for path in sorted((data / "raw").glob("*.jsonl")) for row in json_rows(path)])
    check(len(raw) == 300 and set(raw) - gold.keys() == set(meta["confirmed_hold_ids"])
          and len(gold) == 296 and gold.keys() <= raw.keys() and prompts.keys() == gold.keys(), "Freeze coverage")
    check(all(set(p) == {"example_id", "query_text"} and p["query_text"] == raw[i]["query_text"]
              for i, p in prompts.items()), "Blind prompts changed")
    check({i: {**v, "query_text": prompts[i]["query_text"]} for i, v in gold.items()} ==
          indexed(json_rows(export / "evaluator/test-gold.jsonl")), "RQ1/RQ2 labels or text changed")
    for filename, hash_value in meta["files_sha256"].items():
        check(sha(freeze / filename) == hash_value, f"Original freeze hash: {filename}")

    original = root / "reports/working-catalog-2026-11-25/catalog.csv"
    cat = indexed(csv_rows(original), "song_id")
    annotated = csv_rows(export / "catalog.csv")
    fields = ("song_id", "title", "primary_artist")
    check(len(cat) == 795 and [tuple(r[k] for k in fields) for r in cat.values()] ==
          [tuple(r[k] for k in fields) for r in annotated], "Candidate or ordering mismatch")
    check(sha(data / "adaptation-base-ranks-v1/test/predictions.jsonl") ==
          sha(report / "minilm-run-v1/predictions.jsonl"), "Rebound MiniLM test ranks changed")
    families = indexed(csv_rows(export / "families.csv"), "song_id")
    check(cat.keys() == families.keys(), "Family coverage")
    ledger = indexed(csv_rows(export / "assignments.csv"))
    raw_role_sizes = Counter(r["role"] for r in ledger.values())
    check(raw_role_sizes == {"source_train": 48, "target_train": 50, "dev": 30, "test": 296}, "Role budgets")
    groups = defaultdict(set)
    for i, r in ledger.items():
        answers = set(json.loads(r["accepted_song_ids"]))
        check(answers and answers <= cat.keys() and r["review_status"] == "approved", f"Assignment: {i}")
        if r["role"] == "test":
            check(i in gold and answers == set(gold[i]["accepted_song_ids"]) and r["condition"] == gold[i]["condition"],
                  f"Role ledger / answer discrepancy: {i}")
        groups[r["role"]].update(families[s]["split_group_id"] for s in answers)
    check(all(not left.intersection(right) for left, right in combinations(groups.values(), 2)), "Cross-role family")
    check(Counter(raw[i]["intended_song_id"] for i, g in gold.items() if g["condition"] == CONDS[1]) ==
          Counter(raw[i]["intended_song_id"] for i, g in gold.items() if g["condition"] == CONDS[2]), "Unmatched rosters")

    metrics = {(None, r["method"], r["condition"]): r for r in csv_rows(report / "comparison-v1/summary.csv")}
    metrics.update({(int(r["seed"]), r["method"], r["condition"]): r
                    for r in csv_rows(compare / "per-seed-summary.csv")})
    expected_aggregates = {(r["arm"], r["condition"]): r for r in csv_rows(compare / "aggregate-summary.csv")}
    lexical_hashes = json.loads((report / "lexical-run-v1/manifest.json").read_bytes())["output_files_sha256"]
    runs = [(None, m, report / "lexical-run-v1" / f"{m}-predictions.jsonl") for m in ("exact", "fuzzy")]
    runs.append((None, "multilingual-minilm", report / "minilm-run-v1/predictions.jsonl"))
    runs.extend((s, arm, report / f"adaptation-head-runs-v1/seed-{s}/{arm}/test/predictions.jsonl")
                for s in SEEDS for arm in ("en", "k50"))
    summaries = defaultdict(list)
    for seed, method, path in runs:
        partial = method in ("exact", "fuzzy")
        expected_hash = lexical_hashes[path.name] if partial else json.loads(
            (path.parent / "manifest.json").read_bytes())["predictions_sha256"]
        check(sha(path) == expected_hash, f"Prediction hash: {path}")
        pred = indexed(json_rows(path))
        check(pred.keys() == gold.keys(), f"Query coverage: {path}")
        counts = defaultdict(list)
        for i, r in pred.items():
            ranked = r["ranked_song_ids"]
            check(len(set(ranked)) == len(ranked) and set(ranked) <= cat.keys()
                  and (partial or len(ranked) == len(cat)), f"Invalid ranking: {method}/{i}")
            counts[gold[i]["condition"]].append(outcomes(ranked, set(gold[i]["accepted_song_ids"])))
        for c, n in zip(CONDS, (96, 100, 100), strict=True):
            values = counts[c]
            row = metrics[seed, method, c]
            hits = [sum(v[j] for v in values) for j in (0, 1)]
            check(len(values) == n == int(row["n"]) and hits == [int(row[k]) for k in ("top1_hits", "top5_hits")],
                  f"Published counts differ: {method}/{seed}/{c}")
            summaries[method, c].append(tuple(statistics.mean(v[j] for v in values) for j in range(3)))

    output = []
    for (method, c), values in summaries.items():
        means = [statistics.mean(v[j] for v in values) for j in range(3)]
        if method in ("en", "k50"):
            agg = expected_aggregates[method, c]
            for j, k in enumerate(("top1", "hit5")):
                check(math.isclose(float(agg[k + "_mean"]), means[j], abs_tol=1e-12)
                      and math.isclose(float(agg[k + "_sd_across_orders"]), statistics.stdev(v[j] for v in values),
                                       abs_tol=1e-12), f"Published aggregate differs: {method}/{c}")
        output.append(dict(method=method, condition=c, n_per_order=sum(g["condition"] == c for g in gold.values()),
                           orders=len(values), top1_mean=f"{means[0]:.6f}", hit5_mean=f"{means[1]:.6f}",
                           set_recall5_mean=f"{means[2]:.6f}"))
    return output


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=ROOT)
    args = p.parse_args()
    rows = verify(args.root)
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
