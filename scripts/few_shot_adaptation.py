"""Fit a CPU ranking head on English labels, adapt on nested target labels, or predict."""

import argparse
import csv
import json
import math
import platform
import sys
import time
from collections import Counter
from pathlib import Path

from scripts import adaptation_freeze as freeze
from scripts import retrieval_baselines as lexical
from scripts.adaptation_freeze import (
    BUDGETS, SOURCE, TARGET, Catalog, packed, query_set_sha256, sha,
)


def config() -> dict:
    paths = [Path(__file__), Path(freeze.__file__), Path(lexical.__file__), Path(freeze.reservations.__file__)]
    return {"algorithm": "full-catalog online linear margin head v1", "epochs_per_stage": 1,
            "margin": 1.0, "step": 0.5, "source_replay": False,
            "features": ["exact_reciprocal_rank", "title_token_coverage", "artist_token_coverage"],
            "optional_feature": "frozen_backbone_reciprocal_rank",
            "tie_break": "ascending song_id", "target_sampling": "sha256(target:seed:example_id)",
            "source_order": "ascending example_id",
            "implementation_sha256": {p.name: sha(p.read_bytes()) for p in paths}}


def read_base(directory: Path | None, catalog: Catalog, records: dict):
    """Optional frozen, role-local rank feature. Never run or import a supplied model."""
    if directory is None:
        return None, {}, None
    meta = json.loads((directory / "manifest.json").read_bytes())
    data = (directory / "predictions.jsonl").read_bytes()
    if (meta["catalog_sha256"] != catalog.sha256 or meta["predictions_sha256"] != sha(data)
            or meta["query_set_sha256"] != query_set_sha256(records)):
        raise ValueError("backbone catalog, prompt set, or predictions hash mismatch")
    identity = {"method": freeze.text(meta["method"], "backbone method"),
                "config_sha256": freeze.checksum(meta["config_sha256"], "backbone config")}
    ranks = {}
    for line in data.splitlines():
        row = json.loads(line)
        if not isinstance(row, dict) or row.keys() != {"example_id", "ranked_song_ids"}:
            raise ValueError("backbone predictions must be label-free ID/ranking rows")
        eid, ids = freeze.text(row["example_id"], "example_id"), row["ranked_song_ids"]
        if (eid in ranks or eid not in records or not isinstance(ids, list)
                or not all(isinstance(sid, str) and sid in catalog.rows for sid in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError(f"{eid}: invalid backbone ranking")
        ranks[eid] = {sid: 1 / i for i, sid in enumerate(ids, 1)}
    if ranks.keys() != records.keys():
        raise ValueError("incomplete backbone prompt coverage")
    return identity, ranks, sha(data)


def tokens(value: str) -> frozenset[str]:
    return frozenset(lexical.fold_accents(lexical.normalize(value)).split())


class Head:
    """Only query text and public candidate identity/title/artist enter the features."""

    def __init__(self, catalog: Catalog, weights: list[float]):
        self.songs = [{k: row[k] for k in ("song_id", "title", "primary_artist")}
                      for row in catalog.rows.values()]
        self.fields = [(s["song_id"], tokens(s["title"]), tokens(s["primary_artist"]))
                       for s in self.songs]
        self.weights = weights.copy()

    def features(self, query: str, base: dict | None):
        exact = {sid: 1 / i for i, sid in enumerate(lexical.rank_exact(query, self.songs), 1)}
        words = tokens(query)
        for sid, title, artist in self.fields:
            vector = (exact.get(sid, 0.0), len(words & title) / max(1, len(title)),
                      len(words & artist) / max(1, len(artist)))
            yield sid, vector if base is None else (*vector, base.get(sid, 0.0))

    def score(self, vector) -> float:
        return sum(w * x for w, x in zip(self.weights, vector, strict=True))

    def rank(self, query: str, base: dict | None) -> list[str]:
        return [sid for _, sid in sorted((-self.score(x), sid)
                                         for sid, x in self.features(query, base))]

    def update(self, query: str, positives: set[str], base: dict | None, recipe: dict):
        # One margin constraint per example, not one training example per accepted ID.
        good = []
        hardest, high = (), -math.inf
        for sid, x in self.features(query, base):
            if sid in positives:
                good.append(x)
                continue
            score = self.score(x)
            if score > high:  # catalog order breaks ties
                hardest, high = x, score
        if hardest:
            mean = [sum(column) / len(good) for column in zip(*good)]
            if self.score(mean) - high < recipe["margin"]:
                self.weights = [w + recipe["step"] * (p - n)
                                for w, p, n in zip(self.weights, mean, hardest, strict=True)]


def write_bundle(out: Path, files: dict[str, bytes]):
    out.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        (out / name).write_bytes(data)


def preflight(args, catalog: Catalog) -> int:
    report = {"candidate_count": len(catalog.rows), "catalog_sha256": catalog.sha256}
    missing = [k for k in ("families", "assignments")
               if getattr(args, k) is None or not getattr(args, k).is_file()]
    if missing:
        report.update(metadata_ready_for_full_design=False, missing_metadata=missing,
                      counts=None, target_budget_available=None)
        print(json.dumps(report, sort_keys=True))
        return 2
    lock, readiness = freeze.audit(catalog, args.families.read_bytes(),
                                   args.assignments.read_bytes(), args.provenance, args.fictional)
    report.update(readiness)
    if args.out is not None and not report["missing_required_roles"]:
        write_bundle(args.out, {"lock.json": packed(lock) + b"\n",
                                "readiness.json": packed(report) + b"\n"})
    print(json.dumps(report, sort_keys=True))
    return 0 if report["metadata_ready_for_full_design"] else 2


def read_model(path: Path, lock_hash: str, catalog: Catalog, recipe: dict):
    data = path.read_bytes()
    model = json.loads(data)
    if (model["lock_sha256"] != lock_hash or model["catalog_sha256"] != catalog.sha256
            or model["config"] != recipe):
        raise ValueError("model has different catalog, freeze or implementation/configuration")
    weights = model["weights"]
    if (len(weights) != len(recipe["features"]) + int(model["backbone"] is not None)
            or not all(isinstance(w, (int, float)) and math.isfinite(w) for w in weights)):
        raise ValueError("invalid model weights")
    return model, sha(data)


def selection(records: dict, ordered_ids: list[str]) -> dict:
    return {"actual_examples": len(ordered_ids), "example_ids": ordered_ids,
            "conditions": dict(Counter(records[eid]["condition"] for eid in ordered_ids))}


def runtime(start: float) -> dict:
    return {"wall_seconds": time.monotonic() - start, "machine": platform.machine(),
            "python": platform.python_version(), "platform": platform.system()}


def fit(args, catalog: Catalog, lock: dict, lock_hash: str, recipe: dict) -> None:
    start = time.monotonic()
    source = args.command == "fit-source"
    role = SOURCE if source else TARGET
    budget = 0 if source else args.budget
    parent_hash = None
    if source:
        ordered = sorted(lock["partitions"][SOURCE])
        model = {"seed": args.seed, "lock_sha256": lock_hash, "catalog_sha256": catalog.sha256,
                 "data_kind": lock["data_kind"], "config": recipe, "target": selection({}, [])}
    else:
        model, parent_hash = read_model(args.source_model, lock_hash, catalog, recipe)
        if model["target_budget"] != 0 or model["source_checkpoint_sha256"] is not None:
            raise ValueError("each adaptation must start from the same English-only checkpoint")
        pool = lock["partitions"][TARGET]
        if len(pool) < budget:
            raise ValueError(f"requested {budget} distinct target examples; only {len(pool)} assigned")
        ordered = freeze.target_order(pool, model["seed"])[:budget]

    records = freeze.read_requests(args.train_dir / f"{role}.jsonl", role, lock,
                                   set(catalog.rows), set(ordered))
    identity, ranks, rank_hash = read_base(args.base_ranks, catalog, records)
    if source:
        model["backbone"] = identity
        weights = [0.0] * (len(recipe["features"]) + int(identity is not None))
        model["source"] = selection(records, ordered)
    else:
        if identity != model["backbone"]:
            raise ValueError("adaptation must use the frozen source backbone")
        weights = model["weights"]
        model["target"] = selection(records, ordered)
    head = Head(catalog, weights)
    for eid in ordered:
        row = records[eid]
        head.update(row["query_text"], set(row["accepted_song_ids"]), ranks.get(eid), recipe)
    model.update(weights=head.weights, target_budget=budget, source_checkpoint_sha256=parent_hash)
    model[f"{role}_base_predictions_sha256"] = rank_hash
    model_bytes = packed(model) + b"\n"
    write_bundle(args.out, {"model.json": model_bytes, "fit_manifest.json": packed({
        "model_sha256": sha(model_bytes), "role": role, "stage_query_set_sha256":
        query_set_sha256({eid: records[eid] for eid in ordered}), **runtime(start)}) + b"\n"})


def predict(args, catalog: Catalog, lock: dict, lock_hash: str, recipe: dict):
    start = time.monotonic()
    model, model_hash = read_model(args.model, lock_hash, catalog, recipe)
    records = freeze.read_requests(args.queries, args.role, lock, set(catalog.rows))
    identity, ranks, rank_hash = read_base(args.base_ranks, catalog, records)
    if identity != model["backbone"]:
        raise ValueError("prediction must use the frozen training backbone")
    head = Head(catalog, model["weights"])
    lines = (packed({"example_id": eid, "ranked_song_ids":
                     head.rank(records[eid]["query_text"], ranks.get(eid))}) + b"\n"
             for eid in sorted(records))
    predictions = b"".join(lines)
    method = f"head-en+k{model['target_budget']}-seed{model['seed']}-{model_hash[:12]}"
    manifest = {"method": method, "catalog_sha256": catalog.sha256, "candidate_count": len(catalog.rows),
                "query_set_sha256": query_set_sha256(records), "predictions_sha256": sha(predictions),
                "prediction_count": len(records), "model_sha256": model_hash, "lock_sha256": lock_hash,
                "role": args.role, "backbone": identity, "base_predictions_sha256": rank_hash,
                "config": recipe, "seed": model["seed"], "data_kind": model["data_kind"],
                "source_examples": model["source"]["actual_examples"],
                "target_examples": model["target"]["actual_examples"], **runtime(start)}
    write_bundle(args.out, {"predictions.jsonl": predictions, "manifest.json": packed(manifest) + b"\n"})


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    sub = root.add_subparsers(dest="command", required=True)
    check = sub.add_parser("preflight", help="metadata only; optionally write a redacted lock")
    check.add_argument("--families", type=Path)
    check.add_argument("--assignments", type=Path)
    check.add_argument("--provenance", help="versioned adjudication/authoring record for this freeze")
    check.add_argument("--fictional", action="store_true", help="test fixtures only")
    source = sub.add_parser("fit-source", help="fit on EN-command/EN-title labels only")
    source.add_argument("--seed", required=True, type=int)
    adapt = sub.add_parser("adapt", help="continue the English-only checkpoint on target labels")
    adapt.add_argument("--source-model", required=True, type=Path)
    adapt.add_argument("--budget", required=True, type=int, choices=BUDGETS)
    pred = sub.add_parser("predict", help="rank one locked partition without gold")
    pred.add_argument("--model", required=True, type=Path)
    pred.add_argument("--queries", required=True, type=Path)
    pred.add_argument("--role", required=True, choices=("dev", "test"))
    for cmd in (source, adapt):
        cmd.add_argument("--train-dir", required=True, type=Path)
    for cmd in (source, adapt, pred):
        cmd.add_argument("--lock", required=True, type=Path)
        cmd.add_argument("--base-ranks", type=Path, help="optional role-local frozen backbone bundle")
    for cmd in (check, source, adapt, pred):
        cmd.add_argument("--catalog", type=Path, required=True)
        cmd.add_argument("--out", type=Path, required=cmd is not check, help="new directory; never overwritten")
    return root


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        catalog = Catalog.read(args.catalog)
        if args.command == "preflight":
            return preflight(args, catalog)
        lock, lock_hash = freeze.read_lock(args.lock, catalog)
        if args.command == "predict":
            predict(args, catalog, lock, lock_hash, config())
        else:
            fit(args, catalog, lock, lock_hash, config())
    except (ValueError, OSError, csv.Error, TypeError, KeyError) as exc:
        print(f"adaptation: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
