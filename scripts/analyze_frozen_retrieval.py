"""Analyze frozen, matched retrieval runs or replay CrossTune's lexical baselines."""

from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import math
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from html import escape
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_data as data
from scripts import recording_reservations as reservations
from scripts.retrieval_baselines import rank_exact, rank_fuzzy


def sha(path: Path) -> str:
    return data.digest(path.read_bytes())


def csv_output(fields, rows) -> str:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def unique(rows, key):
    result = {}
    for row in rows:
        value = data.text_value(row.get(key), key)
        if value in result:
            raise data.DataError(f"Duplicate {key}: {value}")
        result[value] = row
    if not result:
        raise data.DataError(f"No rows with {key}")
    return result


def catalog(path: Path) -> dict:
    rows = data.read_csv(path, ("song_id", "title", "primary_artist"))
    for row in rows:
        for key in ("title", "primary_artist"):
            data.text_value(row[key], key)
    return unique(rows, "song_id")


def query_digest(queries: dict) -> str:
    pairs = sorted((i, q["query_text"]) for i, q in queries.items())
    return data.digest(json.dumps(pairs, ensure_ascii=False, separators=(",", ":")).encode())


def prompts(path: Path) -> dict:
    queries = unique(data.read_jsonl(path), "example_id")
    for q in queries.values():
        data.text_value(q.get("query_text"), "query_text")
    return queries


def checked_ids(values, allowed, field, *, allow_empty=False):
    if (not isinstance(values, list) or (not values and not allow_empty)
            or any(not isinstance(x, str) or x not in allowed for x in values)
            or len(set(values)) != len(values)):
        raise data.DataError(f"Invalid, unknown or duplicate IDs in {field}: {values!r}")
    return values


def baseline_export(path, method, queries, candidates):
    """Project one method from write_predictions JSONL; source labels are not inputs."""
    if any(row.keys() != {"example_id", "query_text"} for row in queries.values()):
        raise data.DataError("Export replay needs a separate ID/text-only prompt file")
    raw = path.read_bytes()
    rankings = {}
    for n, line in enumerate(raw.split(b"\n"), 1):
        if not line.strip():
            continue
        where = f"{path}:{n}"
        row = data.object_value(data.parse_json(line.decode("utf-8"), where), where)
        if data.text_value(row.get("method"), f"{where}: method") != method:
            continue
        i = data.text_value(row.get("example_id"), f"{where}: example_id")
        if i in rankings or i not in queries or row.get("query_text") != queries[i]["query_text"]:
            raise data.DataError(f"{method}/{i}: duplicate, extra or changed prompt in export")
        rankings[i] = checked_ids(row.get("ranked_song_ids"), candidates, where, allow_empty=True)
    if rankings.keys() != queries.keys():
        raise data.DataError(f"{method}: missing exported predictions; use [] for an abstention")
    return rankings, data.digest(raw)


def lexical(args):
    candidates, queries = catalog(args.catalog), prompts(args.queries)
    if not 0 <= args.threshold <= 1:
        raise data.DataError("fuzzy threshold must be in [0,1]")
    exported = None
    provenance = {}
    if args.verify_export is not None:
        exported, digest = baseline_export(args.verify_export, args.method, queries, candidates)
        provenance = {"baseline_export_sha256": digest, "data_kind": "unattested_export"}
    start = perf_counter()
    rows = []
    for i, q in sorted(queries.items()):
        ranking = (rank_exact(q["query_text"], candidates.values()) if args.method == "exact"
                   else rank_fuzzy(q["query_text"], candidates.values(), args.threshold))
        if exported is not None and ranking != exported[i]:
            raise data.DataError(f"{args.method}/{i}: exported ranking differs from frozen replay")
        rows.append({"example_id": i, "ranked_song_ids": ranking})
    text = data.jsonl_text(rows)
    data.save_bundle(args.out, {"predictions.jsonl": text}, {
        "artifact_type": "retrieval_predictions", "method": args.method,
        "catalog_sha256": sha(args.catalog), "query_set_sha256": query_digest(queries),
        "predictions_sha256": data.digest(text.encode()), "catalog_size": len(candidates),
        "runtime_seconds": perf_counter() - start, "fuzzy_threshold": (
            args.threshold if args.method == "fuzzy" else None),
        "ranker_sha256": sha(Path(__file__).with_name("retrieval_baselines.py")),
        "evaluation_tool_sha256": sha(Path(__file__)), "training": "none", **provenance,
    })


def family_map(path, candidates):
    families = unique(data.read_csv(path, ("song_id", "split_group_id", "split")), "song_id")
    if set(candidates) != set(families):
        raise data.DataError("Frozen family/split table must cover exactly the candidate catalog")
    seen = {}
    for i, r in families.items():
        family = data.text_value(r["split_group_id"], f"{i}: split_group_id")
        split = r["split"]
        if split not in {"train", "dev", "test", "distractor"}:
            raise data.DataError(f"{i}: invalid split {split!r}")
        if seen.setdefault(family, split) != split:
            raise data.DataError(f"Family leakage across splits: {family}")
        for key in ("split_group_id", "split"):
            if candidates[i].get(key) and candidates[i][key] != r[key]:
                raise data.DataError(f"{i}: {key} disagrees with the frozen catalog")
    return families


def gold_rows(queries, candidates, families, scope, split):
    seen = set()
    if scope == "reviewed":
        reserved = reservations.family_members(candidates, {s: f["split_group_id"] for s, f in families.items()},
                                                {s: f["split"] for s, f in families.items()})
    for i, q in queries.items():
        condition = q.get("condition")
        if not isinstance(condition, str) or condition not in data.CONDITIONS:
            raise data.DataError(f"{i}: unknown condition")
        ids = checked_ids(q.get("accepted_song_ids"), candidates, f"{i}: accepted_song_ids")
        if "song_id" in q and q["song_id"] not in ids:
            raise data.DataError(f"{i}: declared target must be an accepted catalog ID")
        if any(families[s]["split"] != split for s in ids):
            raise data.DataError(f"{i}: accepted ID outside evaluation split {split}")
        primary = q.get("song_id")
        target_families = {families[s]["split_group_id"] for s in ([primary] if primary else ids)}
        if "split_group_id" in q and q["split_group_id"] not in target_families:
            raise data.DataError(f"{i}: annotated family disagrees with frozen family")
        for s in ids:
            lang = candidates[s].get("title_language")
            if lang and lang != data.CONDITIONS[condition][1]:
                raise data.DataError(f"{i}: title language mismatch for {s}")
        mode = q.get("match_policy", "listed_ids")
        if mode not in ("generic", "exact_version", "listed_ids"):
            raise data.DataError(f"{i}: invalid match_policy")
        if mode == "exact_version" and len(ids) != 1:
            raise data.DataError(f"{i}: an exact-version request needs one resolved catalog ID")
        if q.get("split", split) != split:
            raise data.DataError(f"{i}: annotation split disagrees with the frozen split")
        if scope == "reviewed":
            reservations.check_request(i, reservations.fingerprint(q["query_text"]), split, ids, reserved)
            author = data.text_value(q.get("writer_id"), f"{i}: writer_id")
            reviewer = data.text_value(q.get("reviewer_id"), f"{i}: reviewer_id")
            if (q.get("review_status") != "approved" or data.normalized(author) == data.normalized(reviewer)
                    or q.get("source_type") != "human_authored_declared"):
                raise data.DataError(f"{i}: independent human review declaration required")
            if any(candidates[s].get("title_language") != data.CONDITIONS[condition][1] for s in ids):
                raise data.DataError(f"{i}: reviewed evaluation requires catalog title-language labels")
        key = data.normalized(q["query_text"])
        if key in seen:
            raise data.DataError(f"{i}: duplicate normalized evaluation query")
        seen.add(key)
    if scope == "reviewed" and split == "test" and {q["condition"] for q in queries.values()} != set(data.CONDITIONS):
        raise data.DataError("Reviewed final test requires all three conditions")


def resampling_clusters(queries, families):
    """Connect families that share an ambiguous request, without expanding its gold."""
    parents = {}

    def root(group):
        parents.setdefault(group, group)
        while parents[group] != group:
            parents[group] = parents[parents[group]]
            group = parents[group]
        return group

    for q in queries.values():
        selected = [families[s]["split_group_id"] for s in q["accepted_song_ids"]]
        for group in selected:
            a, b = root(selected[0]), root(group)
            parents[max(a, b)] = min(a, b)
    members = defaultdict(list)
    for group in sorted(parents):
        members[root(group)].append(group)
    return {group: tuple(members[root(group)]) for group in parents}


@dataclass(frozen=True)
class Outcome:
    example_id: str
    family: tuple[str, ...]
    condition: str
    popularity: str
    rank: int | None
    recall5: float = 0.
    accepted_families: tuple[str, ...] = ()

    def metric(self, name):
        if name == "top1":
            return int(self.rank == 1)
        if name == "hit5":
            return int(self.rank is not None and self.rank <= 5)
        if name == "recall5":
            return self.recall5
        if name == "mrr_submitted":
            return 0.0 if self.rank is None else 1.0 / self.rank
        raise ValueError(f"Unknown metric {name}")


def first_rank(ranking, accepted):
    return next((n for n, sid in enumerate(ranking, 1) if sid in accepted), None)


def stratum(ids, groups):
    values = {groups.get(s, "missing") for s in ids}
    return next(iter(values)) if len(values) == 1 else "mixed_accepted"


def summarize(clustered, repetitions, seed):
    """Query-weighted point estimate; resample whole families, not individual queries."""
    clusters = [(sum(v), len(v)) for _, v in sorted(clustered.items())]
    point = sum(s for s, _ in clusters) / sum(n for _, n in clusters)
    if len(clusters) < 2 or repetitions == 0:
        return point, "", ""
    rng = random.Random(seed)
    estimates = []
    for _ in range(repetitions):
        draw = rng.choices(clusters, k=len(clusters))
        estimates.append(sum(s for s, _ in draw) / sum(n for _, n in draw))
    estimates.sort()
    return point, estimates[math.floor(.025 * (repetitions-1))], estimates[math.ceil(.975 * (repetitions-1))]


def metric_table(method, outcomes, baseline, reps, seed):
    strata = defaultdict(list)
    for i, result in outcomes.items():
        for axis, level in (("overall", "all"), ("condition", result.condition),
                            ("popularity", result.popularity)):
            strata[axis, level].append(i)
    for (axis, level), ids in sorted(strata.items()):
        n_families = len({family for i in ids for family in outcomes[i].accepted_families})
        for metric in ("top1", "hit5", "recall5", "mrr_submitted"):
            clusters = defaultdict(list)
            for i in ids:
                difference = outcomes[i].metric(metric) - (baseline[i].metric(metric) if baseline else 0)
                clusters[outcomes[i].family].append(difference)
            point, lo, hi = summarize(clusters, reps, seed)
            yield dict(method=method, axis=axis, level=level, n_queries=len(ids), n_families=n_families,
                       n_clusters=len(clusters), metric=metric, estimate=point, ci_low=lo, ci_high=hi)


def chart(table, scope, axis, *, delta=False):
    bars = [r for r in table if r["axis"] == axis and r["metric"] == "top1"]
    h = 90 + 25 * len(bars)
    title = escape(f"{'Paired change in Top-1' if delta else 'Top-1 accuracy'} by {axis} | "
                   f"{scope} | scale {'−1 to +1' if delta else '0 to 1'}")
    scale = 175 if delta else 350
    zero = 600 if delta else 425
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="880" height="{h}" viewBox="0 0 880 {h}">',
             f'<title>{title}</title>',
             '<rect width="100%" height="100%" fill="white"/>', '<g font-family="sans-serif" font-size="13">',
             f'<text x="15" y="24">{title}</text>']
    for j, r in enumerate(bars):
        y = 54 + 25*j
        label = escape(f'{r["method"]} / {r["level"]} (n={r["n_queries"]}, f={r["n_families"]})')
        val = r["estimate"]
        parts.extend([f'<text x="8" y="{y}">{label}</text>',
                      f'<rect x="425" y="{y-12}" width="350" height="14" fill="#e9edf0"/>',
                      f'<rect x="{min(zero, zero+scale*val):.2f}" y="{y-12}" '
                      f'width="{scale*abs(val):.2f}" height="14" fill="#246b80"/>',
                      f'<text x="785" y="{y}">{val:.3f}</text>'])
        if r["ci_low"] != "":
            parts.append(f'<path d="M {zero+scale*r["ci_low"]:.2f} {y-5} '
                         f'H {zero+scale*r["ci_high"]:.2f}" stroke="#1d1d1d" stroke-width="2"/>')
    parts.append(f'<text x="15" y="{h-10}">n = queries; f = families. Lines: descriptive 95% family-bootstrap intervals when available.</text>')
    return "\n".join([*parts, "</g></svg>\n"])


def score(args):
    if args.bootstrap < 0 or (args.bootstrap and args.bootstrap < 100):
        raise data.DataError("bootstrap repetitions must be zero or at least 100")
    candidates = catalog(args.catalog)
    families = family_map(args.families, candidates)
    queries = prompts(args.gold)
    gold_rows(queries, candidates, families, args.scope, args.split)
    groups = {}
    if args.popularity:
        rows = unique(data.read_csv(args.popularity, ("song_id", "popularity_group")), "song_id")
        if not set(rows) <= set(candidates):
            raise data.DataError("Popularity file contains unknown catalog IDs")
        groups = {k: data.text_value(r["popularity_group"], "popularity_group") for k, r in rows.items()}
    csha, qsha = sha(args.catalog), query_digest(queries)
    clusters = resampling_clusters(queries, families)
    reports, events, inputs, errors = {}, [], {}, []
    for path in args.run:
        manifest = data.read_json(path)
        name = data.text_value(manifest.get("method"), "method")
        if name in reports:
            raise data.DataError(f"Duplicate method label: {name}")
        if manifest.get("role", args.split) != args.split:
            raise data.DataError(f"{name}: prediction role disagrees with evaluation split")
        if args.scope == "reviewed" and manifest.get("data_kind", "reviewed") != "reviewed":
            raise data.DataError(f"{name}: non-reviewed prediction run cannot be reported as reviewed")
        predictions = path.parent / "predictions.jsonl"
        if (manifest.get("catalog_sha256") != csha or manifest.get("query_set_sha256") != qsha
                or manifest.get("predictions_sha256") != sha(predictions)):
            raise data.DataError(f"{name}: catalog, query set or prediction hash mismatch")
        pred = unique(data.read_jsonl(predictions), "example_id")
        if set(pred) != set(queries):
            raise data.DataError(f"{name}: missing/extra prediction rows; use [] for an abstention")
        outcomes = {}
        for i, q in sorted(queries.items()):
            ids = q["accepted_song_ids"]
            if pred[i].keys() != {"example_id", "ranked_song_ids"}:
                raise data.DataError(f"{name}/{i}: prediction rows must contain only example_id and ranked_song_ids")
            ranked = checked_ids(pred[i].get("ranked_song_ids"), candidates, f"{name}/{i}", allow_empty=True)
            rank = first_rank(ranked, set(ids))
            target_families = sorted({families[s]["split_group_id"] for s in ids})
            family = clusters[target_families[0]]
            pop = stratum(ids, groups)
            recall = len(set(ranked[:5]) & set(ids)) / len(ids)
            outcomes[i] = Outcome(i, family, q["condition"], pop, rank, recall, tuple(target_families))
            error = ("correct" if rank == 1 else "abstained" if not ranked else
                     "wrong_version_or_family_member" if families[ranked[0]]["split_group_id"] in target_families else
                     "wrong_song_same_artist" if candidates[ranked[0]]["primary_artist"] in
                     {candidates[s]["primary_artist"] for s in ids} else "wrong_artist")
            row = dict(example_id=i, method=name, condition=q["condition"], popularity_group=pop,
                       family=target_families[0] if len(target_families) == 1 else None,
                       accepted_families=target_families, resampling_cluster=list(family),
                       query_text=q["query_text"], accepted_song_ids=ids,
                       ranked_song_ids=ranked, first_accepted_rank=rank, error_category=error)
            events.append(row)
            if error != "correct":
                errors.append({k: row[k] for k in ("example_id", "method", "condition",
                                                  "query_text", "error_category")} |
                              {"accepted_families": json.dumps(target_families), "top1_song_id": ranked[0] if ranked else "",
                               "accepted_song_ids": json.dumps(ids), "first_accepted_rank": rank})
        reports[name] = outcomes
        depths = [len(row["ranked_song_ids"]) for row in pred.values()]
        inputs[name] = {"manifest_sha256": sha(path), "predictions_sha256": sha(predictions),
                        "min_depth": min(depths), "max_depth": max(depths),
                        "full_catalog_rankings": depths.count(len(candidates)), "n_queries": len(depths)}
    if args.baseline and args.baseline not in reports:
        raise data.DataError("Comparison baseline must be one of the supplied method labels")
    table = [row for name, obs in reports.items() for row in metric_table(name, obs, None, args.bootstrap, args.seed)]
    gains = [row for name, obs in reports.items() if args.baseline and name != args.baseline
             for row in metric_table(name, obs, reports[args.baseline], args.bootstrap, args.seed)]
    cols = list(table[0])
    errcols = ("example_id", "method", "condition", "accepted_families", "query_text", "error_category",
               "top1_song_id", "accepted_song_ids", "first_accepted_rank")
    scope_label = f"{args.scope} / {args.split}"
    charts = {"condition_top1.svg": chart(table, scope_label, "condition")}
    if args.popularity:
        charts["popularity_top1.svg"] = chart(table, scope_label, "popularity")
    if gains:
        charts["paired_top1.svg"] = chart(gains, f"{scope_label} vs {args.baseline}", "condition", delta=True)
    data.save_bundle(args.out, {"metrics.csv": csv_output(cols, table), "paired_deltas.csv": csv_output(cols, gains),
        "per_query.jsonl": data.jsonl_text(events), "errors.csv": csv_output(errcols, errors),
        **charts}, {
            "artifact_type": "retrieval_evaluation", "evaluation_tool_sha256": sha(Path(__file__)),
            "scope": args.scope, "split": args.split, "catalog_sha256": csha, "catalog_size": len(candidates),
            "families_sha256": sha(args.families), "gold_sha256": sha(args.gold), "query_set_sha256": qsha,
            "popularity_sha256": sha(args.popularity) if args.popularity else None,
            "runs": inputs, "paired_reference": args.baseline,
            "bootstrap_unit": "song family; families linked by a shared accepted set are resampled together",
            "bootstrap_repetitions": args.bootstrap, "bootstrap_seed": args.seed,
            "human_review": "Declarations only; never inferred by this program.",
        })


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    rank = sub.add_parser("lexical", help="No fit; only example ID and text are used")
    rank.add_argument("--queries", type=Path, required=True)
    rank.add_argument("--method", choices=("exact", "fuzzy"), required=True)
    rank.add_argument("--threshold", type=float, default=.75)
    rank.add_argument("--verify-export", type=Path, metavar="JSONL",
                      help="Verify this method's saved baseline rows by replay on ID/text-only prompts (smoke only)")
    evaluate = sub.add_parser("score")
    evaluate.add_argument("--gold", type=Path, required=True)
    evaluate.add_argument("--families", type=Path, required=True)
    evaluate.add_argument("--run", action="append", type=Path, required=True, help="One prediction manifest per method")
    evaluate.add_argument("--scope", choices=("smoke", "reviewed"), required=True)
    evaluate.add_argument("--split", choices=("dev", "test"), required=True)
    evaluate.add_argument("--popularity", type=Path)
    evaluate.add_argument("--baseline")
    evaluate.add_argument("--bootstrap", type=int, default=1000)
    evaluate.add_argument("--seed", type=int, default=388)
    for p in (rank, evaluate):
        p.add_argument("--catalog", type=Path, required=True)
        p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        (lexical if args.command == "lexical" else score)(args)
    except (data.DataError, reservations.ReservationError, OSError, csv.Error, UnicodeDecodeError) as exc:
        logging.error("%s", exc)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
