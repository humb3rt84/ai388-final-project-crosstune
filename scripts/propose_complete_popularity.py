"""Local complete-case proposal. Replacements get their own IDs, counts and receipts."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import audit_catalog
import curate_catalog
import prepare_data as data
from scripts import listenbrainz_client as lb
from scripts import listenbrainz_popularity as pop

SEED = "CrossTune-local-800-v1"
ANCHOR = "3f288b3a-3270-4984-9638-201c4d6754d3"  # Motivating Callaíta recording; not a review vote.
BAD_BUNNY = "89aa5ecb-59ad-46f5-b3eb-2d424e941f19"
FROZEN = "1b1e6c1c6a39abc01405f067897305b195ff868b7a12ad46350c072a521f0248"
PILOT_BUNDLE = ROOT / "reports/popularity-design-2026-11-22"
DEFAULT_CACHE = ROOT / "data/cache"
DEFAULT_METADATA = ROOT.parent / "CrossTune/data/cache"
DEFAULT_OUTPUT = ROOT / "reports/propuesta-800-listenbrainz-2026-11-22"


@dataclass(frozen=True)
class Candidate:
    sid: str
    title: str
    artist: str
    aid: str
    mid: str
    family: str


def candidate(title: str, artist: str, aid: str, mid: str) -> Candidate:
    return Candidate(data.song_id(aid, title), title, artist, aid, mid,
                     curate_catalog.family_suggestion({"title": title, "primary_artist_mbid": aid}))


def needs_eligibility_review(title: str, artist: str) -> bool:
    stripped = title.strip()
    return bool(audit_catalog.non_song_reason(title, artist) or
                (stripped.startswith("[") and stripped.endswith("]")) or
                (stripped.startswith("<") and stripped.endswith(">")))


def metadata_pool(aid: str, directory: Path, manifest: dict):
    """Replay the original identity-only browse pages, checked against the November collection."""
    receipts = []
    items = []
    sources = {r["url"]: r for r in manifest["source_requests"]}
    pages = set(next(r["sampled_page_indices"] for r in manifest["sampling"] if r["artist_mbid"] == aid))
    found = set()
    for url, receipt in sorted(sources.items()):
        endpoint = urlsplit(url)
        query = parse_qs(endpoint.query)
        if endpoint.path != "/ws/2/recording" or query.get("artist") != [aid]:
            continue
        offset = int(query["offset"][0])
        if offset//100 not in pages:
            continue
        envelope = data.read_json(directory / (data.digest(url.encode())+".json"))
        response = envelope["response"]
        if (envelope["url"] != url or envelope["retrieved_at_utc"] != receipt["retrieved_at_utc"] or
                data.digest(data.json_text(response).encode()) != receipt["response_sha256"] or
                response["recording-offset"] != offset):
            raise ValueError(f"metadata page does not match frozen collection receipt: {url}")
        found.add(offset//100)
        receipts.append(receipt)
        for r in response["recordings"]:
            if r.get("video") is True:
                continue
            items.append({"recording_mbid":r["id"], "recording_name":r["title"],
                          "artist_mbids":[c["artist"]["id"] for c in r["artist-credit"]]})
    if not pages or found != pages:
        raise ValueError(f"incomplete frozen metadata pages for {aid}")
    return items, receipts


def pool_for(artist: str, aid: str, items: list, original_families: set[str],
             original_ids: set[str], original_mbids: set[str]) -> list[Candidate]:
    by_mbid = {}
    ambiguous = set()
    for item in items:
        item = data.object_value(item, "discovery recording")
        artist_ids = item.get("artist_mbids")
        if not isinstance(artist_ids, list) or not artist_ids or artist_ids[0] != aid:
            continue  # secondary or unidentifiable credit
        title = item.get("recording_name")
        if not isinstance(title, str) or not data.folded(title) or needs_eligibility_review(title, artist):
            continue
        mid = data.mbid(item["recording_mbid"])
        song = candidate(title, artist, aid, mid)
        if song.sid in original_ids or song.family in original_families or mid in original_mbids:
            continue
        if by_mbid.setdefault(mid, song) != song:
            ambiguous.add(mid)
    return sorted((r for m, r in by_mbid.items() if m not in ambiguous), key=lambda r: (
        not (r.aid == BAD_BUNNY and r.mid == ANCHOR),
        data.digest(f"{SEED}|{aid}|{r.mid}".encode()), r.mid))


def select(pools: dict[str, list[Candidate]], quotas: Counter, lookup):
    chosen: dict[str, list[tuple[Candidate, lb.Observation]]] = defaultdict(list)
    used_families, used_mbids, used_ids = set(), set(), set()
    position = Counter()
    attempts = Counter()
    while True:
        hand = []
        for aid, quota in sorted(quotas.items()):
            need = quota - len(chosen[aid])
            if need <= 0:
                continue
            i = position[aid]
            if i >= len(pools[aid]):
                raise ValueError(f"{aid}: exhausted candidates; still need {need} real counts; no output")
            group = pools[aid][i:i+need+4]
            hand.extend(group)
            position[aid] += len(group)
        if not hand:
            break
        requested = {r.mid for r in hand}
        measured = lookup(requested)
        if set(measured) != requested:
            raise ValueError("incomplete recording-count response map")
        for r in hand:
            attempts[r.aid] += 1
            obs = measured[r.mid]
            if len(chosen[r.aid]) == quotas[r.aid] or obs.counts.users is None:
                continue
            if r.sid in used_ids or r.mid in used_mbids or r.family in used_families:
                continue
            used_ids.add(r.sid)
            used_mbids.add(r.mid)
            used_families.add(r.family)
            chosen[r.aid].append((r, obs))
    return chosen, attempts


def result_row(song: Candidate, count: int, stamp: str, receipt: str, origin: str) -> dict[str, str]:
    if type(count) is not int or count < 0:
        raise ValueError("real nonnegative integer required; no imputation")
    lb.check_timestamp(stamp)
    return dict(song_id=song.sid, title=song.title, primary_artist=song.artist, primary_artist_mbid=song.aid,
                recording_mbid=song.mid, popularity=str(count), row_origin=origin,
                retrieved_at_utc=stamp, response_sha256=receipt)


def validate(rows, old, retained, ledger):
    if len(rows) != len(old):
        raise ValueError("incorrect proposal size")
    if any(not isinstance(v, str) or not v.strip() for row in rows for v in row.values()):
        raise ValueError("empty output cell")
    if any(not r["popularity"].isascii() or not r["popularity"].isdecimal() for r in rows):
        raise ValueError("non-numeric popularity")
    if len({r["song_id"] for r in rows}) != len(rows) or len({r["recording_mbid"] for r in rows}) != len(rows):
        raise ValueError("duplicate song ID or recording MBID")
    if Counter(r["primary_artist_mbid"] for r in rows) != Counter(s.aid for s in old.values()):
        raise ValueError("artist quotas changed")
    actual = {r["song_id"] for r in rows}
    dropped = set(old) - set(retained)
    if actual & old.keys() != set(retained) or len(ledger) != len(dropped):
        raise ValueError("lost a measured original or recycled an old ID")
    if ({r["removed_song_id"] for r in ledger} != dropped or
            {r["proposed_song_id"] for r in ledger} != actual-set(retained)):
        raise ValueError("replacement ledger does not reconcile")


def prepare(out: Path, cache: Path, offline: bool, metadata_cache: Path = DEFAULT_METADATA) -> dict:
    if out.is_symlink() or out.resolve().is_relative_to((ROOT/"data").resolve()):
        raise ValueError("write the proposal separately, outside the input data")
    data.require_new_output(out)
    pop.verify(pop.SNAPSHOT)
    raw = (pop.SNAPSHOT/"popularity.csv").read_bytes()
    if lb.sha256(raw) != FROZEN:
        raise ValueError("not the agreed frozen starting snapshot")
    observations = {r["song_id"]: r for r in pop.csv_rows(raw)}
    source = pop.frozen_rows(pop.CATALOG, ROOT)
    old, artist_names, original_mbids = {}, {}, set()
    for r in source:
        candidates = json.loads(r["recording_candidates_json"])
        original_mbids.update(data.mbid(c["mbid"]) for c in candidates)
        song = candidate(r["title"], r["primary_artist"], r["primary_artist_mbid"],
                         pop.anchor(r["metadata_source_url"], candidates))
        if song.sid != r["song_id"] or not song.mid or observations[song.sid]["recording_mbid"] != song.mid:
            raise ValueError(f"original identity drift: {r['song_id']}")
        old[song.sid] = song
        artist_names[song.aid] = song.artist
    if len(old) != 800 or set(old) != set(observations):
        raise ValueError("original catalog must contain the 800 frozen entries")
    data.verify_bundle(PILOT_BUNDLE, "popularity_design_support")
    pilot = {r["song_id"] for r in data.read_csv(PILOT_BUNDLE/"pilot_targets.csv", ("song_id",))}
    client = lb.Client()
    missing = [s.mid for s in old.values() if observations[s.sid]["total_user_count"] == ""]
    rechecked = lb.collect_observations(missing, cache/"lb-exact-missing-recheck-20261122-2126.sqlite3",
                                        offline=offline, client=client)
    retained, holes, recheck_log = {}, defaultdict(list), []
    for sid, s in old.items():
        p = observations[sid]
        if p["total_user_count"] != "":
            retained[sid] = result_row(s, int(p["total_user_count"]), p["retrieved_at_utc"],
                                        p["response_sha256"], "retained")
            continue
        obs = rechecked[s.mid]
        recheck_log.append(dict(song_id=sid, recording_mbid=s.mid, check_status=obs.counts.status,
                                retrieved_at_utc=obs.retrieved_at_utc, response_sha256=obs.response_sha256))
        if obs.counts.users is None:
            holes[s.aid].append(s)
        else:
            retained[sid] = result_row(s, obs.counts.users, obs.retrieved_at_utc, obs.response_sha256, "recovered_exact")
    quotas = Counter({aid: len(songs) for aid, songs in holes.items()})
    print(f"Verified {len(rechecked)} exact rechecks: {len(old)-sum(quotas.values())} retained, "
          f"{sum(quotas.values())} replacements needed", flush=True)
    pooled, receipts = {}, {}
    collection = data.verify_bundle(ROOT/"data/collection-v1", "collection")
    for aid in sorted(quotas):
        items, receipts[aid] = metadata_pool(aid, metadata_cache, collection)
        if aid == BAD_BUNNY:
            example = ROOT/"reports/listenbrainz-callaita-2026-11-22"
            data.verify_bundle(example, "out_of_catalog_popularity_observation")
            ref = data.read_json(example/"callaita.json")
            if ref["recording_mbid"] != ANCHOR or ref["artist_credit"] != "Bad Bunny & Tainy":
                raise ValueError("motivating example identity changed")
            items.append({"recording_mbid":ANCHOR, "recording_name":ref["title"], "artist_mbids":[aid]})
        pooled[aid] = pool_for(artist_names[aid], aid, items, {s.family for s in old.values()}, set(old), original_mbids)
        print(f"{artist_names[aid]}: {len(pooled[aid])} candidate IDs, {quotas[aid]} vacancies", flush=True)
    chosen, attempts = select(pooled, quotas, lambda mids: lb.collect_observations(
        mids, cache/"complete-proposal-v1-candidates.sqlite3", offline=offline, client=client))
    slots = dict(retained)
    ledger = []
    for aid in sorted(holes):
        for old_song, (new, obs) in zip(sorted(holes[aid], key=lambda r: r.sid), chosen[aid], strict=True):
            slots[old_song.sid] = result_row(new, obs.counts.users, obs.retrieved_at_utc,
                                            obs.response_sha256, "proposed_replacement")
            ledger.append(dict(primary_artist=old_song.artist, removed_song_id=old_song.sid,
                               removed_title=old_song.title, removed_recording_mbid=old_song.mid,
                               removed_was_pilot="yes" if old_song.sid in pilot else "no",
                               proposed_song_id=new.sid, proposed_title=new.title, proposed_recording_mbid=new.mid,
                               popularity=str(obs.counts.users), review_status="pending"))
    rows = [slots[sid] for sid in old]
    validate(rows, old, retained, ledger)
    for table in (ledger, recheck_log):
        if any(not str(value).strip() for row in table for value in row.values()):
            raise ValueError("unexpected blank in audit table")
    per_artist = [{"primary_artist": name, "original_rows": sum(s.aid == aid for s in old.values()),
                   "replacements": quotas[aid], "candidate_ids_checked": attempts[aid]}
                  for aid, name in sorted(artist_names.items())]
    info = dict(status="LOCAL_PROPOSAL_NOT_BENCHMARK", provider="ListenBrainz", endpoint=lb.ENDPOINT,
                metric="total_user_count", seed=SEED, catalog_sha256=pop.INPUTS[pop.CATALOG],
                original_popularity_sha256=FROZEN, original_rows=len(old), original_observed=len(old)-len(missing),
                exact_rechecked=len(rechecked), exact_newly_observed=len(missing)-len(ledger),
                retained=len(retained), replaced=len(ledger), final_rows=len(rows), numeric_values=len(rows),
                blank_cells=0, genuine_observed_zeros=sum(r["popularity"]=="0" for r in rows),
                retained_title_eligibility_flags=sum(needs_eligibility_review(r["title"], r["primary_artist"])
                                                     for r in retained.values()),
                pilot_original_targets=len(pilot), pilot_originals_still_present=len(pilot & retained.keys()),
                removed_pilot_targets=[r["removed_title"] for r in ledger if r["removed_was_pilot"]=="yes"],
                callaita_in_proposal=any(r["recording_mbid"]==ANCHOR for r in rows),
                selection="Only candidates with measured POST recording counts, same first-credited artist; "
                          "exclude frozen IDs, candidate MBIDs and proposed families. Stable hash order, "
                          "except the prespecified Callaíta anchor if eligible. Candidate identities come from the original archived "
                          "MusicBrainz browse pages plus that anchor. All numeric popularity values are from ListenBrainz only.",
                limits="Coverage and browse-page selection bias; do not transfer labels, approved queries, roles or frozen popularity thresholds to replacements.",
                artists=per_artist, identity_only_metadata_receipts=receipts)
    files = {"popularidad_800_sin_vacios.csv": data.csv_text(rows, list(rows[0])),
             "sustituciones.csv": data.csv_text(ledger, ("primary_artist","removed_song_id","removed_title",
                 "removed_recording_mbid","removed_was_pilot","proposed_song_id","proposed_title",
                 "proposed_recording_mbid","popularity","review_status")),
             "reconsulta.csv": data.csv_text(recheck_log, ("song_id","recording_mbid","check_status","retrieved_at_utc","response_sha256")),
             "resumen.json": data.json_text(info)}
    data.save_bundle(out, files, {"artifact_type":"complete_popularity_proposal", "provider":"ListenBrainz",
                                  "script_sha256": data.digest(Path(__file__).read_bytes()), "seed":SEED,
                                  "catalog_sha256":pop.INPUTS[pop.CATALOG], "base_popularity_sha256":FROZEN})
    return info


def verify_saved(out: Path, cache: Path) -> dict:
    """Independently check values against frozen rows and hashed individual API responses."""
    data.verify_bundle(out, "complete_popularity_proposal")
    pop.verify(pop.SNAPSHOT)
    base = {r["song_id"]:r for r in pop.csv_rows((pop.SNAPSHOT/"popularity.csv").read_bytes())}
    src = {r["song_id"]: r for r in pop.frozen_rows(pop.CATALOG, ROOT)}
    rows = data.read_csv(out/"popularidad_800_sin_vacios.csv", ("song_id","recording_mbid","popularity","row_origin"))
    ledger = pop.csv_rows((out/"sustituciones.csv").read_bytes())
    summary = data.read_json(out/"resumen.json")
    if (len(rows) != 800 or not all(len({r[k] for r in rows}) == 800 for k in ("song_id", "recording_mbid"))
            or any(not str(v).strip() for table in (rows, ledger) for r in table for v in r.values())):
        raise ValueError("invalid size, duplicated identity or blank cell")
    lookup = {r["song_id"]:r for r in rows}
    ids = {r["recording_mbid"] for r in base.values() if r["total_user_count"]==""}
    checks = lb.collect_observations(ids, cache/"lb-exact-missing-recheck-20261122-2126.sqlite3", offline=True)
    removed = set()
    for sid, record in base.items():
        count, stamp, sha = record["total_user_count"], record["retrieved_at_utc"], record["response_sha256"]
        if count == "":
            check = checks[record["recording_mbid"]]
            if check.counts.users is None:
                removed.add(sid)
                continue
            count, stamp, sha = str(check.counts.users), check.retrieved_at_utc, check.response_sha256
        r = lookup.get(sid)
        if not r or (r["popularity"],r["retrieved_at_utc"],r["response_sha256"],r["recording_mbid"]) != (
                count,stamp,sha,record["recording_mbid"]) or any(r[k]!=src[sid][k] for k in ("title","primary_artist","primary_artist_mbid")):
            raise ValueError(f"{sid}: retained popularity or identity does not match source")
    if (removed & lookup.keys() or len(ledger)!=len(removed) or {r["removed_song_id"] for r in ledger}!=removed
            or {r["proposed_song_id"] for r in ledger} != lookup.keys()-src.keys()):
        raise ValueError("replacement ledger and exact rechecks disagree")
    if ledger:
        dbpath = cache/"complete-proposal-v1-candidates.sqlite3"
        with closing(sqlite3.connect(dbpath.resolve().as_uri()+"?mode=ro", uri=True)) as db:
            for entry in ledger:
                old = src[entry["removed_song_id"]]
                r = lookup[entry["proposed_song_id"]]
                if (r["primary_artist_mbid"]!=old["primary_artist_mbid"] or entry["popularity"]!=r["popularity"]
                        or r["song_id"]!=data.song_id(r["primary_artist_mbid"],r["title"]) or
                        r["recording_mbid"]!=entry["proposed_recording_mbid"] or r["row_origin"]!="proposed_replacement"):
                    raise ValueError("wrong artist, identity or count in replacement")
                blob = db.execute("SELECT body FROM batches WHERE endpoint=? AND response_sha=? AND retrieved_at=?",
                                  (lb.ENDPOINT,r["response_sha256"],r["retrieved_at_utc"])).fetchone()
                if blob is None or lb.sha256(blob[0])!=r["response_sha256"]:
                    raise ValueError("missing or corrupted ListenBrainz recording response")
                hits = [x for x in json.loads(blob[0]) if x["recording_mbid"]==r["recording_mbid"]]
                if (len(hits)!=1 or type(hits[0]["total_user_count"]) is not int or
                        hits[0]["total_user_count"]<0 or str(hits[0]["total_user_count"])!=r["popularity"]):
                    raise ValueError("proposed count not found for exact MBID in source response")
    if Counter(r["primary_artist_mbid"] for r in rows)!=Counter(r["primary_artist_mbid"] for r in src.values()):
        raise ValueError("artist distribution changed")
    if summary["replaced"]!=len(removed) or summary["numeric_values"]!=len(rows):
        raise ValueError("summary counts disagree")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--metadata-cache", type=Path, default=DEFAULT_METADATA,
                        help="read-only archived identity metadata used for the original collection")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--verify", action="store_true", help="verify existing output against offline source receipts")
    args = parser.parse_args()
    try:
        r = verify_saved(args.out, args.cache) if args.verify else prepare(args.out, args.cache, args.offline, args.metadata_cache)
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        parser.exit(2, f"error: {exc}\n")
    print(f"{r['numeric_values']} observed counts; {r['blank_cells']} blank cells. "
          f"{r['retained']} originals, {r['replaced']} replacements. Saved: {args.out}")


if __name__ == "__main__":
    main()
