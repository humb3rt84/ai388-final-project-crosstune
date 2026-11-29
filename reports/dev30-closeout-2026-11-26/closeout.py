"""Reproduce the recorded-target development analysis from private, pinned inputs."""

import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path


HERE = Path(__file__).resolve().parent
CONDITIONS = ("EN_cmd_EN_title", "EN_cmd_ES_title", "ES_cmd_ES_title")
HANDOFF = "reports/dev30-minilm-handoff-2026-11-25/CrossTune-dev30-for-Ashka.zip"
PLAN = "reports/experiment-split-proposal-2026-11-25/request-plan.csv"
PILOTS = ("data/english-title-requests-2026-11-22/requests.jsonl",
          "data/paired-spanish-requests-2026-11-17/requests.jsonl")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def packed(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")


def read_csv(raw):
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline="")))


def write_csv(path, rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def jsonlines(raw):
    return [json.loads(line) for line in raw.split(b"\n") if line.strip()]


def key(text):
    folded = unicodedata.normalize("NFD", text.casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in folded if not unicodedata.combining(c))))


def controls(metadata, catalog, plan, protocol):
    held = {i for r in plan for i in json.loads(r["candidate_answer_ids"])}
    dev = {i for r in plan if r["proposed_role"] == "dev" for i in json.loads(r["candidate_answer_ids"])}
    require(held <= catalog.keys() and len(dev) == 20, "Reservation inventory changed")
    dev_artists = {key(catalog[i]["primary_artist"]) for i in dev}
    held_titles = {key(re.split(r"[([]", catalog[i]["title"])[0]) for i in held}
    held_mbids = {catalog[i]["recording_mbid"] for i in held}
    eligible = []
    for r in metadata:
        if (r["association_status"] != "corroborated_exact" or r["eligibility_status"] != "metadata_candidate"
                or r["title_language_ai"] not in {"en", "es"} or r["song_id"] in held
                or key(r["primary_artist"]) in dev_artists or key(r["title"]) in held_titles
                or re.search(r"[()[\]/]|\b(live|remix|instrumental|demo|remaster(?:ed)?)\b", r["title"], re.I)
                or any(key(a) in dev_artists for a in json.loads(r["artist_credits_json"]))
                or any(x["mbid"] in held_mbids for x in json.loads(r["recording_candidates_json"]))):
            continue
        eligible.append(r)
    frequency = Counter(key(r["title"]) for r in eligible)
    eligible = sorted((r for r in eligible if frequency[key(r["title"])] == 1),
                      key=lambda r: digest((protocol["roster_hash_prefix"] + r["song_id"]).encode()))
    songs, examples = {}, {"en": [], "target": []}
    for lang, n in (("en", protocol["source_songs"]), ("es", protocol["target_songs"])):
        picked = [r for r in eligible if r["title_language_ai"] == lang][:n]
        require(len(picked) == n, f"Insufficient disjoint metadata for {lang}: expected {n}")
        for index, r in enumerate(picked):
            sid, title, artist = r["song_id"], r["title"], r["primary_artist"]
            songs[sid] = {k: r[k] for k in ("song_id", "title", "primary_artist")}
            if lang == "en":
                texts = ((CONDITIONS[0], f"Play {title} by {artist}."), (CONDITIONS[0], f"Find {title}."))
            elif index % 2 == 0:
                texts = ((CONDITIONS[1], f"Play {title} by {artist}."), (CONDITIONS[2], f"Busca {title}."))
            else:
                texts = ((CONDITIONS[1], f"Find {title}."), (CONDITIONS[2], f"Pon {title} de {artist}."))
            for k, (cond, text) in enumerate(texts):
                examples["en" if lang == "en" else "target"].append(
                    {"example_id": f"synthetic-{lang}-{sid}-{k}", "condition": cond, "query_text": text, "song_id": sid})
    normalized = [key(r["query_text"]) for pool in examples.values() for r in pool]
    require(len(songs) == sum(protocol[k] for k in ("source_songs", "target_songs"))
            and len(normalized) == len(set(normalized)) == len(songs) * protocol["prompts_per_training_song"]
            and not set(normalized).intersection(key(r["query_text"]) for r in plan), "Duplicate/overlapping training data")
    return songs, examples


def run(repo, gpu, work, out):
    protocol = json.loads((HERE / "protocol.json").read_bytes())
    commit = protocol["handoff_commit"]
    sources = {}

    def blob(ref, path):
        raw = subprocess.check_output(["git", "-C", str(repo), "show", f"{ref}:{path}"])
        sources[f"{ref}:{path}"] = digest(raw)
        return raw

    packet = blob(commit, HANDOFF)
    require(digest(packet) == protocol["packet_sha256"], "Unexpected handoff archive")
    with zipfile.ZipFile(io.BytesIO(packet)) as z:
        z.extractall(work)
    kit = work / "CrossTune-dev30"
    subprocess.run([sys.executable, "-B", str(kit / "run_dev.py"), "--check-output", str(gpu)], check=True)
    engine = work / "engine"
    for path in ("prepare_data.py", "scripts/retrieval_baselines.py", "scripts/adaptation_freeze.py",
                 "scripts/few_shot_adaptation.py"):
        target = engine / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob(commit, path))
    sys.path.insert(0, str(engine))
    from scripts.adaptation_freeze import Catalog
    from scripts.few_shot_adaptation import Head, config
    from scripts.retrieval_baselines import rank_exact, rank_fuzzy

    catalog_path = kit / "catalog.csv"
    require(catalog_path.read_bytes() == blob(protocol["catalog_commit"],
            "reports/working-catalog-2026-11-25/catalog.csv"), "Catalog bytes changed")
    full = Catalog.read(catalog_path)
    prompts = {r["example_id"]: r["query_text"] for r in jsonlines((kit / "dev-prompts.jsonl").read_bytes())}
    plan = read_csv(blob(protocol["plan_commit"], PLAN))
    roster, training = controls(read_csv(blob(commit, "data/curation-v2/research_candidates.csv")), full.rows, plan, protocol)
    pool = Catalog(dict(sorted(roster.items())), digest(packed(roster)))
    methods = {
        "exact": {i: rank_exact(text, full.rows.values()) for i, text in prompts.items()},
        "fuzzy": {i: rank_fuzzy(text, full.rows.values(), 0.75) for i, text in prompts.items()},
        "MiniLM": {r["example_id"]: r["ranked_song_ids"] for r in jsonlines((gpu / "predictions.jsonl").read_bytes())},
    }
    enrolled = {"source": len(training["en"]), "target": len(training["target"])}
    recipe = config()
    source = Head(pool, [0.0, 0.0, 0.0])
    for r in sorted(training["en"], key=lambda r: r["example_id"]):
        source.update(r["query_text"], {r["song_id"]}, None, recipe)
    weights = {"EN-head": list(source.weights)}
    for seed in protocol["adaptation_order_seeds"]:
        head = Head(pool, source.weights)
        for r in sorted(training["target"], key=lambda r: digest(f'target:{seed}:{r["example_id"]}'.encode())):
            head.update(r["query_text"], {r["song_id"]}, None, recipe)
        weights[f"EN+20-s{seed}"] = list(head.weights)
    for name, w in weights.items():
        infer = Head(full, w)
        methods[name] = {i: infer.rank(text, None) for i, text in prompts.items()}

    targets = {}
    for path in PILOTS:
        for r in jsonlines(blob(commit, path)):
            i = r["example_id"]
            ids = r["accepted_song_ids"]
            require(i not in targets and prompts.get(i) == r["query_text"] and len(ids) == 1
                    and ids[0] in full.rows and r["condition"] in CONDITIONS, f"Original target mismatch: {i}")
            targets[i] = (r["condition"], ids[0])
    proposed = {r["example_id"]: (r["condition"], json.loads(r["candidate_answer_ids"]))
                for r in plan if r["proposed_role"] == "dev"}
    require(set(prompts) == set(targets) == set(proposed) and len(targets) == 30
            and all(proposed[i] == (c, [s]) for i, (c, s) in targets.items())
            and Counter(c for c, _ in targets.values()) == dict.fromkeys(CONDITIONS, 10), "Incomplete/mismatched pilot")
    metric_rows, cases, pairs = [], [], []
    for name, ranks in methods.items():
        require(ranks.keys() == targets.keys(), f"{name}: prompt mismatch")
        outcomes = {}
        for i, (cond, sid) in sorted(targets.items()):
            ranking = ranks[i]
            require(len(ranking) == len(set(ranking)) and set(ranking) <= full.rows.keys(), f"Invalid ranking: {name}/{i}")
            pos = ranking.index(sid) + 1 if sid in ranking else 0
            outcomes[i] = (pos == 1, 1 <= pos <= 5)
            top = full.rows[ranking[0]] if ranking else None
            cases.append({"method": name, "example_id": i, "condition": cond, "target_id": sid,
                          "target_title": full.rows[sid]["title"], "target_artist": full.rows[sid]["primary_artist"],
                          "first_id": ranking[0] if ranking else "", "first_title": top["title"] if top else "",
                          "first_artist": top["primary_artist"] if top else "", "target_rank": pos or "",
                          "returned_count": len(ranking)})
        for cond in ("overall", *CONDITIONS):
            group = [i for i, (c, _) in targets.items() if cond == "overall" or c == cond]
            top1, hit5 = (sum(outcomes[i][j] for i in group) for j in (0, 1))
            metric_rows.append({"method": name, "condition": cond, "n": len(group), "first": top1, "within_5": hit5,
                                "first_rate": f"{top1/len(group):.4f}", "within_5_rate": f"{hit5/len(group):.4f}"})
        mixed = {s: i for i, (c, s) in targets.items() if c == CONDITIONS[1]}
        spanish = {s: i for i, (c, s) in targets.items() if c == CONDITIONS[2]}
        require(mixed.keys() == spanish.keys() and len(mixed) == 10, "Incomplete matched frame pairs")
        states = Counter((outcomes[i][0], outcomes[spanish[s]][0]) for s, i in mixed.items())
        pairs.append({"method": name, "songs": 10, "both_first": states[True, True], "EN_only_first": states[True, False],
                      "ES_only_first": states[False, True], "neither_first": states[False, False]})
    out.mkdir()
    write_csv(out / "metrics.csv", metric_rows)
    write_csv(out / "paired-frames.csv", pairs)
    write_csv(out / "per-request.csv", cases)
    write_csv(out / "synthetic-training.csv", training["en"] + training["target"])
    write_json(out / "models.json", {"weights": weights, "recipe": recipe, "counts": enrolled,
                                      "training_artists": sorted({r["primary_artist"] for r in roster.values()}),
                                      "training_roster_hash": pool.sha256})
    for name in weights:
        with (out / f"{name}-predictions.jsonl").open("xb") as f:
            for i, ids in sorted(methods[name].items()):
                f.write(packed({"example_id": i, "ranked_song_ids": ids}) + b"\n")
    write_json(out / "run.json", {"scope": "recorded-target development only", "git_inputs": sources,
               "python": sys.version.split()[0], "source_code_sha256": digest(Path(__file__).read_bytes()),
               "protocol_sha256": digest((HERE / "protocol.json").read_bytes()), "catalog_sha256": full.sha256,
               "query_set_sha256": json.loads((kit / "INPUTS.json").read_bytes())["query_set_sha256"],
               "gpu_inputs": {s: digest((gpu / s).read_bytes()) for s in ("predictions.jsonl", "manifest.json")},
               "outputs_sha256": {p.name: digest(p.read_bytes()) for p in sorted(out.iterdir())}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("repo", "gpu", "out"):
        parser.add_argument("--" + option, required=True, type=Path)
    args = parser.parse_args()
    destination = args.out.resolve()
    if destination.exists() or args.out.is_symlink():
        parser.error("output must be a new directory")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        base = Path(tmp)
        run(args.repo.resolve(), args.gpu.resolve(), base, base / "results")
        (base / "results").rename(destination)
    print(f"Written: {destination}")
