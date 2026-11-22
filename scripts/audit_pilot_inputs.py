"""Offline catalog/pilot audit. Read-only: never assigns splits, votes, or relevance."""
from __future__ import annotations

import argparse
import json
import logging
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_data as data

IDENTITY = ("song_id", "title", "primary_artist", "split_group_id", "metadata_source_url", "apple_track_url")


def index(rows, field):
    keyed = {}
    for row in rows:
        key = data.text_value(row.get(field), field)
        if key in keyed:
            raise data.DataError(f"Duplicate {field}: {key}")
        keyed[key] = row
    return keyed


def review_queue(catalog, selected, accepted):
    """Family matches and normalized title variants are candidates for review, not gold."""
    title = data.folded(selected["title"])
    artist = data.folded(selected["primary_artist"])
    return sorted(
        ({"song_id": sid, "title": r["title"], "review_status": r["review_status"],
          "same_family": r["split_group_id"] == selected["split_group_id"]}
         for sid, r in catalog.items() if sid not in accepted and
         (r["split_group_id"] == selected["split_group_id"] or
          (data.folded(r["primary_artist"]) == artist and data.folded(r["title"]).startswith(title)))),
        key=lambda r: r["song_id"])


def verify_snapshot(path, provenance):
    commit = data.text_value(provenance.get("catalog_commit"), "catalog_commit")
    source = Path(data.text_value(provenance.get("catalog_path"), "catalog_path"))
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or source.is_absolute() or ".." in source.parts:
        raise data.DataError("Expected a full commit and relative catalog path in English provenance")
    def git(*args):
        proc = subprocess.run(["git", "-C", str(path.resolve().parent), *args], capture_output=True, text=True)
        if proc.returncode:
            raise data.DataError(f"Could not verify the pinned catalog object: {proc.stderr.strip()}")
        return proc.stdout.strip()
    expected = git("rev-parse", "--verify", f"{commit}:{source.as_posix()}")
    if git("hash-object", "--no-filters", str(path.resolve())) != expected:
        raise data.DataError("Review file bytes differ from the committed provenance snapshot")
    return expected


def audit(collection, review, english, spanish):
    inputs = {"collection": collection, "review": review}
    src = index(data.read_csv(collection, data.CATALOG_FIELDS), "song_id")
    cat = index(data.read_csv(review, IDENTITY + ("review_status", "title_language", "association_status",
                                                "eligibility_status")), "song_id")
    if cat.keys() != src.keys():
        raise data.DataError("Reviewed IDs must match the original collection")
    collisions, recording_ids, languages = defaultdict(list), defaultdict(set), Counter()
    for sid, r in cat.items():
        if any(r[k] != src[sid][k] for k in ("title", "primary_artist", "metadata_source_url")):
            raise data.DataError(f"{sid}: identity/source drift between collection and review")
        data.text_value(r["split_group_id"], "split_group_id")
        collisions[data.folded(r["primary_artist"]), data.folded(r["title"])].append(sid)
        mbids = json.loads(src[sid]["recording_candidates_json"])
        if not isinstance(mbids, list) or not mbids:
            raise data.DataError(f"{sid}: recording candidate list missing")
        for x in mbids:
            recording_ids[data.mbid(x["mbid"])].add(sid)
        languages[r["title_language"]] += 1

    provenance = data.read_json(english / "authoring_provenance.json")
    source_blob = verify_snapshot(review, provenance)
    packets, all_ids, queue, en_form = {}, set(), {}, []
    for label, folder in (("EN", english), ("ES", spanish)):
        selection = data.read_csv(folder/"catalog_selection.csv", IDENTITY)
        by_song = index(selection, "song_id")
        for sid, row in by_song.items():
            if sid not in cat or any(row[k] != cat[sid][k] for k in IDENTITY):
                raise data.DataError(f"{label}: {sid}: selection metadata/links differ from reviewed catalog")
        if label == "ES":
            path = folder / "selection_review.csv"
            inputs["ES_selection_review"] = path
            votes = index(data.read_csv(path, IDENTITY+("title_language", "review_status", "version_status")), "song_id")
            if votes.keys() != by_song.keys() or any(
                any(votes[s][k] != by_song[s][k] for k in IDENTITY) or
                (votes[s]["title_language"], votes[s]["review_status"], votes[s]["version_status"]) !=
                ("es", "approved", "confirmed") for s in by_song):
                raise data.DataError("ES selection differs from Humberto's recorded source decisions")
        elif any((cat[s]["review_status"], cat[s]["title_language"]) != ("approved", "en") for s in by_song):
            raise data.DataError("English selection not approved/English in the specified source snapshot")
        qs = index(data.read_jsonl(folder/"requests.jsonl"), "example_id")
        if qs.keys() & all_ids:
            raise data.DataError("Duplicate example IDs across packets")
        all_ids.update(qs)
        if label == "EN":
            selections = index(selection, "example_id")
            if selections.keys() != qs.keys():
                raise data.DataError("English selection/query ID mismatch")
        else:
            selections = {}
            for r in selection:
                for lang in ("en", "es"):
                    i = f"harias_es_20261117_{int(r['pair_number']):02d}_{lang}"
                    if i in selections:
                        raise data.DataError("Duplicate Spanish pair number")
                    selections[i] = r
            if selections.keys() != qs.keys():
                raise data.DataError("Spanish selection/pair number mismatch")
        conditions, group_ids = Counter(), set()
        for i, q in qs.items():
            data.text_value(q.get("query_text"), "query_text")
            target = selections[i]["song_id"]
            accepted = q.get("accepted_song_ids")
            if (not isinstance(accepted, list) or not all(isinstance(s, str) and s in cat for s in accepted)
                    or target not in accepted or len(set(accepted)) != len(accepted)):
                raise data.DataError(f"{i}: invalid accepted IDs or selected target missing")
            expected = ("EN_cmd_EN_title" if label == "EN" else
                        "EN_cmd_ES_title" if i.endswith("_en") else "ES_cmd_ES_title")
            if q.get("condition") != expected:
                raise data.DataError(f"{i}: expected {expected}")
            conditions[expected] += 1
            group_ids.update(cat[s]["split_group_id"] for s in accepted)
            options = review_queue(cat, cat[target], accepted)
            if options:
                queue[i] = options
            if label == "EN":
                en_form.append({
                    "example_id": i, "request_as_submitted": q["query_text"],
                    "submitted_ids_not_a_new_vote": json.dumps(accepted),
                    "candidate_siblings_not_gold": json.dumps([x["song_id"] for x in options]),
                    "source_recording": cat[target]["metadata_source_url"],
                    "comparison_track": cat[target]["apple_track_url"],
                    "reviewer_id": "", "review_status": "", "match_policy": "",
                    "reviewed_accepted_song_ids": "", "review_notes": "",
                })
        packets[label] = {"requests": len(qs), "selected_songs": len(by_song), "conditions": dict(conditions),
                          "selected_artists": len({r["primary_artist"] for r in selection}),
                          "family_ids": sorted(group_ids)}
        for fn in ("requests.jsonl", "authoring_provenance.json", "catalog_selection.csv"):
            inputs[f"{label}_{fn}"] = folder/fn
    report = {
        "status": "NOT_RESEARCH_READY", "scope": "offline structural audit, not independent human review",
        "catalog_rows": len(cat), "family_ids": len({r["split_group_id"] for r in cat.values()}),
        "review_status": dict(Counter(r["review_status"] for r in cat.values())),
        "title_language_in_review_export": dict(languages),
        "association_status": dict(Counter(r["association_status"] for r in cat.values())),
        "normalized_identity_collisions": [sorted(ids) for _, ids in sorted(collisions.items()) if len(ids)>1],
        "recording_mbid_shared_by_pair_ids": {m:sorted(ids) for m,ids in recording_ids.items() if len(ids)>1},
        "anchor_present": any(data.folded(r["title"]) == "callaita" and
                              data.folded(r["primary_artist"]) == "badbunny" for r in cat.values()),
        "packets": packets, "candidate_alternatives_for_review_not_gold": queue,
        "family_overlap_between_packets": sorted(set(packets["EN"]["family_ids"]) & set(packets["ES"]["family_ids"])),
        "source_commit_declared_by_english_packet": provenance["catalog_commit"],
        "verified_english_source_catalog_blob": source_blob,
        "sha256": {k:data.digest(p.read_bytes()) for k,p in inputs.items()},
    }
    return report, en_form


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("collection", "review", "english", "spanish", "out"):
        parser.add_argument("--"+key, type=Path, required=True)
    args = parser.parse_args()
    try:
        report, form = audit(args.collection, args.review, args.english, args.spanish)
        if not form:
            raise data.DataError("No English requests to review")
        data.save_bundle(args.out, {"readiness.json": data.json_text(report),
                                    "english_cross_review_blank.csv": data.csv_text(form, list(form[0]))}, {
            "artifact_type": "pilot_input_audit", "audit_script_sha256": data.digest(Path(__file__).read_bytes())})
    except (OSError, ValueError, KeyError) as exc:
        logging.error("Input audit failed: %s", exc)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
