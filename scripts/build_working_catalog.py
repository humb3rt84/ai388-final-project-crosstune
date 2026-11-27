"""Materialize the dated steward's working catalog. Never assign or approve roles."""

import argparse
import csv
import io
import json
import sys
from collections import Counter
from pathlib import Path

from scripts import adaptation_freeze as freeze
from scripts import recording_reservations as reservations_policy
from scripts.retrieval_baselines import normalize


ROOT = Path(__file__).resolve().parents[1]
REPORT = "reports/propuesta-800-listenbrainz-2026-11-22/"
PLAN = "reports/experiment-split-proposal-2026-11-25/"
BASE = REPORT + "popularidad_800_sin_vacios.csv"
RECHECK = REPORT + "reconsulta.csv"
AMEND = PLAN + "catalog-amendment-proposal.csv"
REQUESTS = PLAN + "request-plan.csv"
SOURCE = PLAN + "english-source-request-review.csv"
ORIGINAL = "data/collection-v1/catalog_candidates.csv"
COUNTS = "data/listenbrainz-popularity-v1/popularity.csv"
ARCHIVE = "data/curation-v2/catalog_review_ashka_2026-11-18.csv"
PINS = {
    BASE: "d19689894b9bb9ab7b972c41c98ce476dfd7ec0010803039888867780030b29a",
    RECHECK: "2457380a72cb5f8f115038c0912c251f846d2074bf51351e42b56b7f72606629",
    AMEND: "f583a039e592ce02e41187edf0c0947eaeda4ed5461dcc4c515cde4d603eea74",
    REQUESTS: "ce6ad085b87d4ed8a210e57b12335486026504f8dcdbc3f2bb52b1f623be0ef7",
    SOURCE: "da676b8073ddb113289d835e869616981b4cc5ffa2757e8429fcf94c3df78ba8",
    ORIGINAL: "1fcf93d44410de7647b50cb14afdc37063da1be33910e1b48106a6548c22a168",
    COUNTS: "1b1e6c1c6a39abc01405f067897305b195ff868b7a12ad46350c072a521f0248",
    ARCHIVE: "9b6cf0c5792169dc7bc06498a28ad08898bd52c886d2c899cb117faa2cf582c5",
}
OMIT = {
    "CT-d6790e25cc21351b2edbb24c": "hold_for_evidence",
    "CT-7da8366c660deb6ab5a17f88": "hold_for_evidence",
    "CT-ce8a3ee4980e74878059fb60": "hold_for_evidence",
    "CT-49a88b92755bba0975a54322": "exclude_current_scope",
    "CT-2d861e53ce0c8462b6421abd": "exclude_current_scope",
    "CT-cd1e86bccfedf69c46182569": "exclude_current_scope",
    "CT-7e8704781e23618a9f7f5c96": "exclude_current_scope",
    "CT-85d9082248c60f0ece04ce72": "exclude_current_scope",
}
BRUNO = "CT-4d6d15235fef138103518789"
GAZZO = "CT-ab5a8b56aae282492e46fc90"
WITHHELD = reservations_policy.WITHHELD
ALLOWED = {"reserve_for_evaluation": {"dev", "test"}, "available_for_source": {freeze.SOURCE}}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(relative):
    data = (ROOT / relative).read_bytes()
    require(freeze.sha(data) == PINS[relative], f"input differs from dated snapshot: {relative}")
    return list(freeze.csv_rows(data, set(), exact=False))


def index(rows, field="song_id"):
    result = {}
    for row in rows:
        key = freeze.text(row[field], field)
        require(key not in result, f"duplicate {field}: {key}")
        result[key] = row
    return result


def csv_bytes(rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def reservations(catalog):
    archive = index(load(ARCHIVE))
    matched = index(load(SOURCE), "intended_song_id")
    result = []
    for named_id, policy in [(BRUNO, "reserve_for_evaluation"), (GAZZO, "available_for_source")]:
        row = matched[named_id]
        hint, artist = row["original_group_hint"], row["artist"]
        stem = normalize(row["title"].partition("(")[0])
        listed = {named_id, *row["related_proposal_ids_to_check"].split(";")}
        seen = {
            sid for sid, item in catalog.items()
            if hint in {archive.get(sid, {}).get(k) for k in ("split_group_id", "split_group_suggestion")}
            or (item["primary_artist"] == artist and normalize(item["title"].partition("(")[0]) == stem)
        }
        require(hint and listed == seen, f"review related versions before using {named_id}")
        for sid in sorted(listed):
            result.append(dict(song_id=sid, title=catalog[sid]["title"], primary_artist=artist,
                               family_hint=hint, named_recording_id=named_id, working_policy=policy,
                               role_approval="pending"))
    return index(result)


def check_roles(rows, catalog_ids, holds, *, proposal=False):
    """Check known exclusions/reservations across every alternative; not a full roles audit."""
    role_key, ids_key = ("proposed_role", "candidate_answer_ids") if proposal else ("role", "accepted_song_ids")
    seen_roles = {}
    counts = Counter()
    reserved = {sid for sid, h in holds.items() if h["working_policy"] == "reserve_for_evaluation"}
    for eid, row in index(rows, "example_id").items():
        role = row[role_key]
        require(role in freeze.ROLES or (proposal and role == WITHHELD), f"{eid}: unknown role")
        ids = freeze.accepted(json.loads(row[ids_key]), catalog_ids)
        normalized_sha = (reservations_policy.fingerprint(row["query_text"]) if proposal else
                          freeze.checksum(row["normalized_query_sha256"], "normalized_query_sha256"))
        reservations_policy.check_request(eid, normalized_sha, role, ids, reserved, proposal=proposal)
        counts[role] += 1
        for sid in ids:
            if sid not in holds or role == WITHHELD:
                continue
            h = holds[sid]
            require(role in ALLOWED[h["working_policy"]], f"{eid}: {sid} is reserved against {role}")
            require(seen_roles.setdefault(h["family_hint"], role) == role,
                    f"{eid}: known family spans multiple roles")
    require(counts, "empty request or assignment ledger")
    return dict(counts)


def materialize():
    base = index(load(BASE))
    amendments = index(load(AMEND))
    original, counts, rechecks = (index(load(path)) for path in (ORIGINAL, COUNTS, RECHECK))
    require(len(base) == 800 and OMIT.keys() <= base.keys(), "wrong candidate input or omissions")
    require(len(amendments) == 3 and amendments.keys().isdisjoint(base), "amendment is not three new IDs")
    catalog, omitted = {}, []
    for sid, row in base.items():
        if sid in OMIT:
            omitted.append({k: row[k] for k in ("song_id", "title", "primary_artist", "recording_mbid")}
                           | {"disposition": OMIT[sid]})
        else:
            require(row["popularity"].isascii() and row["popularity"].isdecimal(), f"{sid}: invalid listener count")
            catalog[sid] = row | {"popularity_status": "returned_counts", "review_status": "pending"}
    for sid, amendment in amendments.items():
        song, pop, check = original[sid], counts[sid], rechecks[sid]
        mbid = pop["recording_mbid"]
        require(amendment["proposed_action"] == "restore_original_id_to_candidate_catalog"
                and (song["title"], song["primary_artist"]) == (amendment["title"], amendment["primary_artist"])
                and song["metadata_source_url"] == amendment["musicbrainz_url"] == f"https://musicbrainz.org/recording/{mbid}"
                and mbid == check["recording_mbid"], f"{sid}: original identity mismatch")
        require(pop["source_status"] == check["check_status"] == "returned_null"
                and pop["total_user_count"] == "", f"{sid}: missing-count evidence changed")
        catalog[sid] = {
            **{k: song[k] for k in ("song_id", "title", "primary_artist", "primary_artist_mbid")},
            "recording_mbid": mbid, "popularity": "", "row_origin": "restored_original_pilot",
            "retrieved_at_utc": check["retrieved_at_utc"], "response_sha256": check["response_sha256"],
            "popularity_status": "returned_null", "review_status": "pending",
        }
    require(len(catalog) == len({r["recording_mbid"] for r in catalog.values()}) == 795,
            "unexpected working catalog size or duplicate recording MBIDs")
    holds = reservations(catalog)
    plan = load(REQUESTS)
    assignments = check_roles(plan, set(catalog), holds, proposal=True)
    dev = [r for r in plan if r["proposed_role"] == "dev"]
    restored = {sid for r in dev for sid in json.loads(r["missing_catalog_ids"])}
    require(restored == amendments.keys() and len(dev) == 30, "development coverage changed")
    files = {
        "catalog.csv": csv_bytes([catalog[sid] for sid in sorted(catalog)]),
        "omissions.csv": csv_bytes(omitted),
        "family-reservations.csv": csv_bytes(list(holds.values())),
    }
    summary = {
        "status": "working_not_frozen", "base_commit": "407ca9a3ca6936de33be932da355a62a8b80452b",
        "inputs_sha256": PINS, "builder_sha256": freeze.sha(Path(__file__).read_bytes()),
        "reservation_policy_sha256": reservations_policy.POLICY_SHA256,
        "outputs_sha256": {name: freeze.sha(data) for name, data in files.items()},
        "eligibility_review_commit": "484e07a2b56e107357e309f1b6a7fd140428fa3d",
        "eligibility_report_sha256": "7345cb121dc3d0d06f4f5a785d1c2caab002080714e61727a00a946db8d237ff",
        "reconciliation": "https://github.com/humb3rt84/ai388-final-project-crosstune/pull/20#issuecomment-7153691451",
        "base_candidates": len(base), "restored": sorted(restored), "omissions": dict(Counter(OMIT.values())),
        "working_candidates": len(catalog),
        "popularity": dict(Counter(r["popularity_status"] for r in catalog.values())),
        "dev_requests_covered": len(dev), "proposed_request_counts": assignments,
        "family_policy_members": dict(Counter(h["working_policy"] for h in holds.values())),
        "roles_approved_by_this_build": 0,
    }
    files["manifest.json"] = (json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
    return files, set(catalog), holds


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path, help="new directory for the working snapshot")
    action.add_argument("--check-assignments", type=Path, help="text-free assignment CSV; partial guard only")
    args = parser.parse_args(argv)
    try:
        files, ids, holds = materialize()
        if args.check_assignments:
            rows = freeze.csv_rows(args.check_assignments.read_bytes(),
                                   {"example_id", "role", "accepted_song_ids", "normalized_query_sha256"}, exact=False)
            print("Coverage and known reservations only:", check_roles(rows, ids, holds))
        else:
            args.out.mkdir(parents=True, exist_ok=False)
            for name, data in files.items():
                (args.out / name).write_bytes(data)
            print(f"{len(ids)} working candidates; no role approvals. Output: {args.out}")
    except (ValueError, OSError, csv.Error, KeyError) as exc:
        print(f"working catalog: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
