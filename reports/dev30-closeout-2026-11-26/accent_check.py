"""Post-hoc ablation: change only accent handling in the project's exact ranker."""

import argparse
import importlib.util
import json
import subprocess
import tempfile
from pathlib import Path

from closeout import HERE, PILOTS, digest, jsonlines, read_csv, require, write_csv


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("repo", "results", "out"):
        p.add_argument("--" + arg, type=Path, required=True)
    args = p.parse_args()
    protocol = json.loads((HERE / "protocol.json").read_bytes())
    run = json.loads((args.results / "run.json").read_bytes())

    def blob(rev, path):
        raw = subprocess.check_output(["git", "-C", str(args.repo), "show", rev + ":" + path])
        require(digest(raw) == run["git_inputs"][rev + ":" + path], "Input revision does not match main analysis")
        return raw

    rev = protocol["handoff_commit"]
    raw = (args.results / "per-request.csv").read_bytes()
    require(digest(raw) == run["outputs_sha256"]["per-request.csv"], "Changed comparison output")
    previous = {r["example_id"]: r for r in read_csv(raw) if r["method"] == "exact"}
    catalog = read_csv(blob(protocol["catalog_commit"], "reports/working-catalog-2026-11-25/catalog.csv"))
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "retrieval_baselines.py"
        path.write_bytes(blob(rev, "scripts/retrieval_baselines.py"))
        spec = importlib.util.spec_from_file_location("frozen_lexical", path)
        if spec is None or spec.loader is None:
            raise ImportError(path)
        lexical = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(lexical)
        fold = lexical.fold_accents
        folded = [{**r, "title": fold(r["title"]), "primary_artist": fold(r["primary_artist"])} for r in catalog]
        output = []
        for packet in PILOTS:
            for row in jsonlines(blob(rev, packet)):
                i, text, = row["example_id"], row["query_text"]
                target, = row["accepted_song_ids"]
                raw_ids = lexical.rank_exact(text, catalog)
                require((raw_ids or [""])[0] == previous[i]["first_id"] and target == previous[i]["target_id"],
                        f"Exact replay differs on {i}")
                ids = lexical.rank_exact(fold(text), folded)
                output.append({"example_id": i, "condition": row["condition"], "target_id": target,
                               "exact_first": (raw_ids or [""])[0], "fold_only_first": (ids or [""])[0],
                               "fold_only_target_rank": ids.index(target) + 1 if target in ids else ""})
    require({r["example_id"] for r in output} == previous.keys() and len(output) == 30, "Incomplete ablation")
    write_csv(args.out, output)
    print("First: exact", sum(r["exact_first"] == r["target_id"] for r in output),
          "; fold-only", sum(r["fold_only_first"] == r["target_id"] for r in output), "/ 30")


if __name__ == "__main__":
    main()
