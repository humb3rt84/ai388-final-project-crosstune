#!/usr/bin/env python3
"""Freeze or verify the ListenBrainz recording-popularity sidecar for CrossTune."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import listenbrainz_client as lb

BASE = "2c692aeaafaf9f984fab64aa0456d9338eb57fc9"
CATALOG = "data/collection-v1/catalog_candidates.csv"
POOL = "data/curation-v2/research_candidates.csv"
INPUTS = {
    CATALOG: "1fcf93d44410de7647b50cb14afdc37063da1be33910e1b48106a6548c22a168",
    POOL: "f84636147aff9b3de85976d4ca7f3ec8a3cea744f3b5372cd8b4bf13705075e9",
}
SNAPSHOT = ROOT / "data/listenbrainz-popularity-v1"
CACHE = ROOT / "data/cache/listenbrainz-popularity-v1.sqlite3"
FIELDS = (
    "song_id", "recording_mbid", "n_recording_candidates", "in_grouping_pool",
    "source_url", "retrieved_at_utc", "response_sha256", "source_status",
    "total_user_count", "total_listen_count", "popularity_group", "grouping_reason",
)
GROUPS = ("low", "high", "missing", "unclassified")


@dataclass(frozen=True)
class Song:
    sid: str
    artist: str
    mbid: str
    n_candidates: int
    eligible: bool


def csv_rows(data: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"), newline=""), strict=True))


def frozen_rows(path: str, root: Path) -> list[dict[str, str]]:
    data = (root / path).read_bytes()
    if lb.sha256(data) != INPUTS[path]:
        raise ValueError(f"{path}: not the frozen input; refusing to query or classify")
    return csv_rows(data)


def anchor(url: str, candidates: list[dict]) -> str:
    """Use the catalog's source recording, not list position or the most popular version."""
    if not url:
        return ""  # no title search, no guessed version
    prefix = "https://musicbrainz.org/recording/"
    mid = url.removeprefix(prefix)
    if (not url.startswith(prefix) or str(UUID(mid)) != mid
            or mid not in {r["mbid"] for r in candidates}):
        raise ValueError("catalog recording URL is not one of its public recording candidates")
    return mid


def load_songs(root: Path = ROOT) -> list[Song]:
    catalog, pool = (frozen_rows(path, root) for path in (CATALOG, POOL))
    eligible = {r["song_id"] for r in pool}
    ids = {r["song_id"] for r in catalog}
    if len(ids) != len(catalog) or len(eligible) != len(pool) or not eligible <= ids:
        raise ValueError("catalog/pool IDs must be unique and the pool a catalog subset")
    songs = []
    for row in catalog:
        candidates = json.loads(row["recording_candidates_json"])
        songs.append(Song(row["song_id"], row["primary_artist"],
                          anchor(row["metadata_source_url"], candidates),
                          len(candidates), row["song_id"] in eligible))
    return sorted(songs, key=lambda song: song.sid)


def classify(users: int | None, eligible: bool, twice_median: int | None) -> tuple[str, str]:
    if users is None:
        return "missing", "no_listener_count"
    if not eligible:
        return "unclassified", "outside_pool"
    if twice_median is None:
        raise ValueError("observed eligible recording without a reference median")
    if 2 * users == twice_median:
        return "unclassified", "median_tie"
    if 2 * users < twice_median:
        return "low", "below_median"
    return "high", "above_median"


def coverage(rows: list[dict]) -> dict:
    groups = Counter(row["popularity_group"] for row in rows)
    return {
        "rows": len(rows),
        "listener_count_present": sum(row["total_user_count"] is not None for row in rows),
        "listener_count_missing": sum(row["total_user_count"] is None for row in rows),
        "listen_count_missing": sum(row["total_listen_count"] is None for row in rows),
        "returned_zero_listeners": sum(row["total_user_count"] == 0 for row in rows),
        "returned_zero_listens": sum(row["total_listen_count"] == 0 for row in rows),
        "groups": {group: groups[group] for group in GROUPS},
        "source_status": dict(Counter(row["source_status"] for row in rows)),
        "grouping_reasons": dict(Counter(row["grouping_reason"] for row in rows)),
    }


def snapshot_bytes(songs: list[Song], observations: dict[str, lb.Observation]) -> dict[str, bytes]:
    expected = {song.mbid for song in songs if song.mbid}
    if observations.keys() != expected:
        raise ValueError("incomplete recording lookup; do not convert a failed request to missing")
    absent = lb.Observation(lb.Counts(None, None, "no_recording_mbid"), "", "")
    values = sorted(count for song in songs if song.eligible
                    if (count := observations.get(song.mbid, absent).counts.users) is not None)
    n = len(values)
    median2 = values[(n - 1) // 2] + values[n // 2] if n else None
    rows = []
    by_artist = defaultdict(list)
    for song in songs:
        obs = observations.get(song.mbid, absent)
        group, reason = classify(obs.counts.users, song.eligible, median2)
        row = dict(song_id=song.sid, recording_mbid=song.mbid, n_recording_candidates=song.n_candidates,
                   in_grouping_pool=int(song.eligible), source_url=lb.ENDPOINT if song.mbid else "",
                   retrieved_at_utc=obs.retrieved_at_utc, response_sha256=obs.response_sha256,
                   source_status=obs.counts.status, total_user_count=obs.counts.users,
                   total_listen_count=obs.counts.listens, popularity_group=group, grouping_reason=reason)
        rows.append(row)
        by_artist[song.artist].append(row)
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    encoded = out.getvalue().encode("utf-8")
    receipts = []
    for batch in lb.batches(expected):
        metadata = {(observations[mid].retrieved_at_utc, observations[mid].response_sha256) for mid in batch}
        if len(metadata) != 1:
            raise ValueError("inconsistent provenance within a recording batch")
        stamp, checksum = metadata.pop()
        receipts.append(dict(request_sha256=lb.sha256(lb.payload(batch)), requested=len(batch), http_status=200,
                             retrieved_at_utc=stamp, response_sha256=checksum,
                             returned=sum(observations[mid].counts.status != "not_returned" for mid in batch)))
    eligible_rows = [r for r in rows if r["in_grouping_pool"]]
    artists = {}
    for artist, subset in by_artist.items():
        pool = [r for r in subset if r["in_grouping_pool"]]
        stats = coverage(pool)
        artists[artist] = dict(catalog_rows=len(subset), catalog_with_listener_count=sum(
            r["total_user_count"] is not None for r in subset), pool_rows=len(pool),
            pool_with_listener_count=stats["listener_count_present"], pool_groups=stats["groups"])
    frequencies = Counter(values)
    summary = {
        "method_id": "listenbrainz-anchor-eligible-median-v1", "catalog_commit": BASE,
        "inputs_sha256": INPUTS, "popularity_csv_sha256": lb.sha256(encoded),
        "source_url": lb.ENDPOINT, "primary_metric": "total_user_count",
        "recording_selection": "metadata_source_url, checked against recording_candidates_json",
        "batch_size": lb.BATCH_SIZE, "unique_recordings_requested": len(expected), "batches": receipts,
        "grouping_pool": POOL, "threshold_rule": "strictly below/above observed pool median; ties unclassified",
        "pool_listener_median": median2 / 2 if median2 is not None else None,
        "pool_distinct_listener_counts": len(frequencies),
        "pool_rows_sharing_a_listener_count": sum(v for v in frequencies.values() if v > 1),
        "pool_rows_tied_at_median": sum(r["grouping_reason"] == "median_tie" for r in eligible_rows),
        "catalog": coverage(rows), "pool": coverage(eligible_rows), "by_primary_artist": artists,
        "artists_with_both_low_and_high_in_pool": sum(
            a["pool_groups"]["low"] > 0 and a["pool_groups"]["high"] > 0 for a in artists.values()),
    }
    return {"popularity.csv": encoded, "summary.json": (json.dumps(
        summary, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")}


def collect(out: Path, cache: Path, offline: bool) -> None:
    if out.exists() or out.is_symlink():
        raise ValueError(f"output already exists: {out}; choose a new directory")
    if cache.resolve().is_relative_to(out.resolve()) or cache.resolve() in {
        (ROOT / p).resolve() for p in INPUTS
    }:
        raise ValueError("keep the private cache separate from inputs and exported outputs")
    songs = load_songs()
    observations = lb.collect_observations((s.mbid for s in songs if s.mbid), cache, offline=offline)
    files = snapshot_bytes(songs, observations)
    out.mkdir(parents=True, exist_ok=False)
    for name, body in files.items():
        with (out / name).open("xb") as stream:
            stream.write(body)


def verify(path: Path) -> None:
    """Rebuild the join, groups, and summary from published counts alone. No API or cache."""
    songs = load_songs()
    observations = {}
    rows = csv_rows((path / "popularity.csv").read_bytes())
    for row in rows:
        mid = row["recording_mbid"]
        if not mid:
            continue
        users, listens = (None if row[key] == "" else int(row[key])
                          for key in ("total_user_count", "total_listen_count"))
        if row["source_status"] == "not_returned" and users is None and listens is None:
            counts = lb.Counts(None, None, "not_returned")
        else:
            counts = lb.Counts.returned(users, listens)
        stamp, checksum = row["retrieved_at_utc"], row["response_sha256"]
        lb.check_timestamp(stamp)
        if not re.fullmatch(r"[0-9a-f]{64}", checksum):
            raise ValueError("invalid response SHA-256")
        observations[mid] = lb.Observation(counts, stamp, checksum)
    for name, expected in snapshot_bytes(songs, observations).items():
        if (path / name).read_bytes() != expected:
            raise ValueError(f"{name}: frozen bytes do not match the reconstructed snapshot")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    get = sub.add_parser("collect", help="write a new snapshot (never overwrites)")
    get.add_argument("--out", required=True, type=Path)
    get.add_argument("--cache", type=Path, default=CACHE)
    get.add_argument("--offline", action="store_true", help="require complete private cache, never POST")
    check = sub.add_parser("verify", help="verify published counts, groups and hashes offline")
    check.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    args = parser.parse_args()
    try:
        if args.command == "collect":
            collect(args.out, args.cache, args.offline)
            print(f"Wrote {args.out}/popularity.csv and summary.json")
        else:
            verify(args.snapshot)
            print(f"Verified {args.snapshot}/popularity.csv and summary.json")
    except (ValueError, OSError, KeyError, csv.Error, sqlite3.Error) as exc:
        parser.exit(1, f"error: {exc}\n")


if __name__ == "__main__":
    main()
