"""Post hoc analyses of the archived CrossTune synthetic-evaluation runs.

Recomputes, from the files archived under reports/synthetic-evaluation-v1 and
data/synthetic-evaluation-v1, the figures that the report labels as post hoc:

  1. a rescoring check of the frozen baselines and the archived head runs;
  2. the head weights and the number of training requests that trigger an update;
  3. exact McNemar tests of the +50 continuation against the English-source head;
  4. recording-level tests (exact sign-flip permutation, cluster bootstrap);
  5. sensitivity of the +50 result to 200 orders of the same 50 target requests;
  6. the command-language comparison on recording-by-planned-style slots;
  7. Top-1 and Hit@5 by planned generation style;
  8. a feature ablation of the head, an untrained equal-weight head, and an
     untrained reciprocal rank fusion of the fuzzy and MiniLM lists.

Nothing in the archive is modified. The head is re-implemented here with a
feature mask and reuses scripts.retrieval_baselines for the lexical features;
section 2 checks that it reproduces the archived weights and rankings.

These analyses were run after the test results were known, on a test set that
had already been inspected. They are diagnostic and do not select a model.

Usage (from the repository root):
    python -m scripts.posthoc_analysis
"""

import argparse
import collections
import csv
import hashlib
import itertools
import json
import math
import random
import sys
from pathlib import Path

CONDS = ["EN_cmd_EN_title", "EN_cmd_ES_title", "ES_cmd_ES_title"]
SHORT = dict(zip(CONDS, ["EN/EN", "EN/ES", "ES/ES"]))
SEEDS = [13, 37, 73]
STYLES = ["full_title_with_artist", "full_title_without_artist",
          "light_text_variation_with_artist", "partial_title_with_artist"]
FEATURES = ["exact_rr", "title_cov", "artist_cov", "minilm_rr"]
MARGIN, STEP = 1.0, 0.5


def jl(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


def first_accepted_rank(ranked, accepted):
    accepted = set(accepted)
    for i, sid in enumerate(ranked, 1):
        if sid in accepted:
            return i
    return None


def top1(r):
    return r == 1


def hit5(r):
    return r is not None and r <= 5


def mcnemar(b, c):
    """Two-sided exact McNemar (binomial) p-value for discordant counts b and c."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def signflip(diffs):
    """Two-sided exact sign-flip permutation p-value for a sum of cluster differences."""
    nz = [d for d in diffs if abs(d) > 1e-12]
    obs = abs(sum(nz))
    if len(nz) > 22:
        raise ValueError("too many nonzero clusters for exact enumeration")
    hits = sum(abs(sum(s * d for s, d in zip(signs, nz))) >= obs - 1e-9
               for signs in itertools.product((1, -1), repeat=len(nz)))
    return hits / 2 ** len(nz)


def validate_replay(weights, archived_weights, rankings, archived_rankings):
    """Reject any change to weights, prompt coverage or complete ranked lists."""
    if weights != archived_weights:
        raise ValueError("Replay weights differ from the archived checkpoint")
    if rankings != archived_rankings:
        raise ValueError("Replay complete rankings differ from the archive")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1],
                    help="repository root (default: the checkout that contains this script)")
    args = ap.parse_args()
    repo = args.repo.resolve()
    sys.path.insert(0, str(repo))
    from scripts import retrieval_baselines as lexical

    R = repo / "reports/synthetic-evaluation-v1"
    D = repo / "data/synthetic-evaluation-v1"
    E = D / "adaptation-export-v1"
    B = D / "adaptation-base-ranks-v1"

    gold = {r["example_id"]: r for r in jl(E / "evaluator/test-gold.jsonl")}
    dev = {r["example_id"]: r for r in jl(E / "evaluator/dev-gold.jsonl")}
    slots = {r["example_id"]: r for r in jl(D / "generation-slots.jsonl")}
    catalog = sorted(csv.DictReader(open(E / "catalog.csv", encoding="utf-8")),
                     key=lambda r: r["song_id"])
    songs = [{k: r[k] for k in ("song_id", "title", "primary_artist")} for r in catalog]

    def ids(cond, pool=gold):
        return sorted(e for e in pool if pool[e]["condition"] == cond)

    def preds(path):
        return {r["example_id"]: r["ranked_song_ids"] for r in jl(path)}

    P = {"exact": preds(R / "lexical-run-v1/exact-predictions.jsonl"),
         "fuzzy": preds(R / "lexical-run-v1/fuzzy-predictions.jsonl"),
         "minilm": preds(R / "minilm-run-v1/predictions.jsonl")}
    for s in SEEDS:
        for arm in ("en", "k50"):
            P[f"{arm}-{s}"] = preds(R / f"adaptation-head-runs-v1/seed-{s}/{arm}/test/predictions.jsonl")
    RK = {m: {e: first_accepted_rank(p[e], gold[e]["accepted_song_ids"]) for e in gold}
          for m, p in P.items()}

    def counts(rk, pool=gold):
        return {c: (sum(top1(rk[e]) for e in ids(c, pool)), sum(hit5(rk[e]) for e in ids(c, pool)),
                    len(ids(c, pool))) for c in CONDS}

    def show(rk, pool=gold):
        return "  ".join(f"{SHORT[c]} {t}/{h} of {n}" for c, (t, h, n) in counts(rk, pool).items())

    def by_recording(example_ids):
        groups = collections.defaultdict(list)
        for e in example_ids:
            groups[slots[e]["intended_song_id"]].append(e)
        return groups

    print("Exploratory post hoc analyses; p-values and intervals are unadjusted for multiple comparisons.")
    print("Style labels are planned generation slots, not independently verified actual request styles.")
    print("# 1. Rescoring check (Top-1 hits / Hit@5 hits of n)")
    for m in P:
        print(f"{m:8s} {show(RK[m])}")
    assert all(RK["en-13"] == RK[f"en-{s}"] for s in SEEDS), "source rankings differ by seed"

    # ---------------------------------------------------------------- head re-implementation
    def tokens(value):
        return frozenset(lexical.fold_accents(lexical.normalize(value)).split())

    fields = [(s["song_id"], tokens(s["title"]), tokens(s["primary_artist"])) for s in songs]
    base = {}
    for role in ("source_train", "target_train", "dev", "test"):
        for r in jl(B / role / "predictions.jsonl"):
            base[r["example_id"]] = {sid: 1 / i for i, sid in enumerate(r["ranked_song_ids"], 1)}
    cache = {}

    def feats(eid, query):
        if eid not in cache:
            exact = {sid: 1 / i for i, sid in enumerate(lexical.rank_exact(query, songs), 1)}
            words = tokens(query)
            cache[eid] = [(sid, (exact.get(sid, 0.0), len(words & t) / max(1, len(t)),
                                 len(words & a) / max(1, len(a)), base[eid].get(sid, 0.0)))
                          for sid, t, a in fields]
        return cache[eid]

    def score(w, x, mask):
        return sum(wi * xi for wi, xi, m in zip(w, x, mask) if m)

    def update(w, row, mask):
        positives, good, hardest, high = set(row["accepted_song_ids"]), [], (), -math.inf
        for sid, x in feats(row["example_id"], row["query_text"]):
            if sid in positives:
                good.append(x)
                continue
            s = score(w, x, mask)
            if s > high:
                hardest, high = x, s
        if hardest:
            mean = [sum(col) / len(good) for col in zip(*good)]
            if score(w, mean, mask) - high < MARGIN:
                return [wi + STEP * (p - n) if m else 0.0
                        for wi, p, n, m in zip(w, mean, hardest, mask)], True
        return w, False

    source = sorted(jl(E / "training/source_train.jsonl"), key=lambda r: r["example_id"])
    target = {r["example_id"]: r for r in jl(E / "training/target_train.jsonl")}

    def fit_source(mask):
        w, n = [0.0] * 4, 0
        for row in source:
            w, changed = update(w, row, mask)
            n += changed
        return w, n

    def target_order(seed):
        return sorted(target, key=lambda e: (hashlib.sha256(f"target:{seed}:{e}".encode()).hexdigest(), e))

    def adapt(w, seed, mask):
        fired = []
        for e in target_order(seed):
            w, changed = update(w, target[e], mask)
            if changed:
                fired.append(e)
        return w, fired

    def rank_lists(w, mask, pool=gold):
        out = {}
        for eid, g in pool.items():
            order = sorted((-score(w, x, mask), sid) for sid, x in feats(eid, g["query_text"]))
            out[eid] = [sid for _, sid in order]
        return out

    def ranks(w, mask, pool=gold):
        return {
            eid: first_accepted_rank(ranked, pool[eid]["accepted_song_ids"])
            for eid, ranked in rank_lists(w, mask, pool).items()
        }

    FULL = (1, 1, 1, 1)
    print("\n# 2. Head weights and updates (features: " + ", ".join(FEATURES) + ")")
    w0, n0 = fit_source(FULL)
    source_rankings = rank_lists(w0, FULL)
    for seed in SEEDS:
        checkpoint = R / f"adaptation-head-runs-v1/seed-{seed}/en/model.json"
        archived_weights = json.loads(checkpoint.read_bytes())["weights"]
        validate_replay(w0, archived_weights, source_rankings, P[f"en-{seed}"])
    archived = json.load(open(R / "adaptation-head-runs-v1/seed-13/en/model.json"))["weights"]
    print(f"source fit: weights {[round(x, 4) for x in w0]}; {n0} of {len(source)} requests trigger an update;"
          f" matches archive: {all(abs(a - b) < 1e-9 for a, b in zip(w0, archived))}")
    for s in SEEDS:
        w, fired = adapt(w0, s, FULL)
        archived = json.load(open(R / f"adaptation-head-runs-v1/seed-{s}/k50/model.json"))["weights"]
        validate_replay(w, archived, rank_lists(w, FULL), P[f"k50-{s}"])
        print(f"+50 seed {s}: weights {[round(x, 4) for x in w]}; {len(fired)} of 50 requests trigger an update;"
              f" matches archive: {all(abs(a - b) < 1e-9 for a, b in zip(w, archived))}")
        for e in fired:
            print(f"     {e}: {target[e]['query_text']}")

    print("\n# 3. Exact McNemar, +50 continuation vs English-source head")
    for name, f in (("Top-1", top1), ("Hit@5", hit5)):
        for c in CONDS:
            for s in SEEDS:
                b = sum(f(RK[f"k50-{s}"][e]) and not f(RK["en-13"][e]) for e in ids(c))
                d = sum(f(RK["en-13"][e]) and not f(RK[f"k50-{s}"][e]) for e in ids(c))
                print(f"{name} {SHORT[c]} seed {s}: gained {b}, lost {d}, p = {mcnemar(b, d):.3f}")

    print("\n# 4. Recording-level tests of the Top-1 gain (mean over the three orders)")
    rng = random.Random(20261128)

    def gain(e):
        return sum(top1(RK[f"k50-{s}"][e]) for s in SEEDS) / 3 - top1(RK["en-13"][e])

    for label, pool in (("EN/ES", ids(CONDS[1])), ("ES/ES", ids(CONDS[2])),
                        ("both Spanish-title conditions", ids(CONDS[1]) + ids(CONDS[2]))):
        groups = by_recording(pool)
        diffs = [sum(gain(e) for e in g) for g in groups.values()]
        keys, boots = list(groups), []
        for _ in range(20000):
            sample = [e for k in (rng.choice(keys) for _ in keys) for e in groups[k]]
            boots.append(100 * sum(gain(e) for e in sample) / len(sample))
        boots.sort()
        print(f"{label}: {len(groups)} recordings, improved {sum(d > 1e-9 for d in diffs)}, worse "
              f"{sum(d < -1e-9 for d in diffs)}; mean gain {100 * sum(diffs) / len(pool):.1f} points, "
              f"95% cluster-bootstrap interval {boots[500]:.1f} to {boots[19499]:.1f}; "
              f"exact sign-flip p = {signflip(diffs):.3f}")

    print("\n# 5. Sensitivity to 200 orders of the same 50 target requests (seeds 1000-1199)")
    hits = {c: [] for c in CONDS}
    hits5 = {c: [] for c in CONDS}
    fired_counts = []
    for s in range(1000, 1200):
        w, fired = adapt(w0, s, FULL)
        rk = ranks(w, FULL)
        fired_counts.append(len(fired))
        for c in CONDS:
            hits[c].append(sum(top1(rk[e]) for e in ids(c)))
            hits5[c].append(sum(hit5(rk[e]) for e in ids(c)))
    for c in CONDS:
        src = counts(RK["en-13"])[c]
        v, v5 = hits[c], hits5[c]
        print(f"{SHORT[c]}: Top-1 hits mean {sum(v) / 200:.2f} (min {min(v)}, max {max(v)}; source {src[0]}); "
              f"above source in {sum(x > src[0] for x in v) / 2:.1f}% of orders, below in "
              f"{sum(x < src[0] for x in v) / 2:.1f}%; Hit@5 hits mean {sum(v5) / 200:.2f} "
              f"(min {min(v5)}, max {max(v5)}; source {src[1]})")
    print(f"updates per order: min {min(fired_counts)}, max {max(fired_counts)}")

    print("\n# 6. Command-language comparison on 100 matched recording-by-planned-style slots (EN/ES vs ES/ES)")
    key = lambda e: (slots[e]["intended_song_id"], slots[e]["style"])
    en = {key(e): e for e in ids(CONDS[1])}
    es = {key(e): e for e in ids(CONDS[2])}
    assert set(en) == set(es) and len(en) == 100
    rec_en, rec_es = by_recording(ids(CONDS[1])), by_recording(ids(CONDS[2]))
    for m in ("exact", "fuzzy", "minilm", "en-13"):
        for name, f in (("Top-1", top1), ("Hit@5", hit5)):
            b = sum(f(RK[m][en[k]]) and not f(RK[m][es[k]]) for k in en)
            d = sum(f(RK[m][es[k]]) and not f(RK[m][en[k]]) for k in en)
            per = [sum(f(RK[m][e]) for e in rec_en[r]) - sum(f(RK[m][e]) for e in rec_es[r]) for r in rec_en]
            pos, neg = sum(x > 0 for x in per), sum(x < 0 for x in per)
            print(f"{m:7s} {name}: correct only with English command {b}, only with Spanish command {d}, "
                  f"McNemar p = {mcnemar(b, d):.4f}; recordings better in English {pos}, in Spanish {neg}, "
                  f"tied {40 - pos - neg}, sign test p = {mcnemar(pos, neg):.4f}")

    print("\n# 7. Top-1 hits / Hit@5 hits by planned generation style (+50 = mean over the three orders)")
    for c in CONDS:
        for st in STYLES:
            pool = [e for e in ids(c) if slots[e]["style"] == st]
            cells = [f"{m} {sum(top1(RK[m][e]) for e in pool)}/{sum(hit5(RK[m][e]) for e in pool)}"
                     for m in ("exact", "fuzzy", "minilm", "en-13")]
            k1 = sum(top1(RK[f"k50-{s}"][e]) for s in SEEDS for e in pool) / 3
            k5 = sum(hit5(RK[f"k50-{s}"][e]) for s in SEEDS for e in pool) / 3
            ranked = sorted(RK["minilm"][e] for e in pool)
            print(f"{SHORT[c]} {st:33s} n={len(pool)}  " + "  ".join(cells)
                  + f"  +50 {k1:.1f}/{k5:.1f}  (MiniLM median rank {ranked[len(ranked) // 2]})")
    for s in SEEDS:
        errs = [e for c in CONDS[1:] for e in ids(c) if not top1(RK[f"k50-{s}"][e])]
        print(f"+50 seed {s}: {len(errs)} Top-1 errors on Spanish titles, "
              f"{sum(slots[e]['style'] == 'partial_title_with_artist' for e in errs)} of them assigned to planned partial-title slots")

    print("\n# 8. Feature ablation at zero target labels, untrained controls, and development check")
    configs = [("all four features (archived)", FULL), ("without MiniLM rank", (1, 1, 1, 0)),
               ("without exact rank", (0, 1, 1, 1)), ("without artist coverage", (1, 1, 0, 1)),
               ("without title coverage", (1, 0, 1, 1))]
    fitted = {}
    for name, mask in configs:
        w, n = fit_source(mask)
        fitted[name] = ranks(w, mask)
        print(f"{name:30s} weights {[round(x, 3) for x in w]}  test: {show(fitted[name])}  |  "
              f"dev: {show(ranks(w, mask, dev), dev)}")
        plus = [ranks(adapt(w, s, mask)[0], mask) for s in SEEDS]
        print(" " * 30 + " +50 mean: " + "  ".join(
            f"{SHORT[c]} {sum(counts(r)[c][0] for r in plus) / 3:.1f}/{sum(counts(r)[c][1] for r in plus) / 3:.1f}"
            for c in CONDS))
    print(f"{'equal weights, all four':30s} test: {show(ranks([1, 1, 1, 1], FULL))}")
    print(f"{'equal weights, lexical three':30s} test: {show(ranks([1, 1, 1, 0], (1, 1, 1, 0)))}")

    def rrf(lists, k=60):
        scores = collections.defaultdict(float)
        for ranked in lists:
            for i, sid in enumerate(ranked, 1):
                scores[sid] += 1 / (k + i)
        return [sid for sid, _ in sorted(scores.items(), key=lambda t: (-t[1], t[0]))]

    fused = {e: first_accepted_rank(rrf([P["fuzzy"][e], P["minilm"][e]]), gold[e]["accepted_song_ids"])
             for e in gold}
    print(f"{'RRF (k=60) of fuzzy and MiniLM':30s} test: {show(fused)}")
    lex = fitted["without MiniLM rank"]
    print("paired Top-1, lexical three-feature source head vs archived runs:")
    for c in CONDS:
        row = []
        for m in ["en-13"] + [f"k50-{s}" for s in SEEDS]:
            b = sum(top1(lex[e]) and not top1(RK[m][e]) for e in ids(c))
            d = sum(top1(RK[m][e]) and not top1(lex[e]) for e in ids(c))
            row.append(f"vs {m}: {b} vs {d} (p = {mcnemar(b, d):.3f})")
        print(f"  {SHORT[c]}  " + "; ".join(row))
    print("paired Hit@5, archived source head vs fuzzy:")
    for c in CONDS:
        b = sum(hit5(RK["en-13"][e]) and not hit5(RK["fuzzy"][e]) for e in ids(c))
        d = sum(hit5(RK["fuzzy"][e]) and not hit5(RK["en-13"][e]) for e in ids(c))
        print(f"  {SHORT[c]}  head only {b}, fuzzy only {d}, p = {mcnemar(b, d):.4f}")


if __name__ == "__main__":
    main()
