#!/usr/bin/env python3
"""Collect public metadata and build review-gated CrossTune text datasets."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import logging
import math
import random
import re
import sys
import tempfile
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable, Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen
from uuid import UUID

from scripts import recording_reservations as reservations


VERSION = "0.1.0"
API = "https://musicbrainz.org/ws/2"
LOG = logging.getLogger("crosstune.data")
Row = dict[str, str]
CONDITIONS = {
    "EN_cmd_EN_title": ("en", "en"),
    "EN_cmd_ES_title": ("en", "es"),
    "ES_cmd_ES_title": ("es", "es"),
}
CATALOG_FIELDS = [
    "song_id", "title", "primary_artist", "primary_artist_mbid",
    "artist_credits_json", "recording_candidates_json", "metadata_source_url",
    "metadata_license", "sampling_group",
]
REVIEW_FIELDS = [
    "song_id", "title", "primary_artist", "title_language", "review_status",
    "reviewer_id", "split_group_id", "review_notes",
]
FINAL_FIELDS = CATALOG_FIELDS + [
    "title_language", "reviewer_id", "split_group_id", "split",
]
ASSOCIATION_FIELDS = [
    "song_id", "title", "primary_artist", "primary_artist_mbid",
    "association_status", "eligibility_status", "apple_artist_id", "apple_title",
    "apple_artist", "apple_track_url", "evidence_ids_json",
]
HUMAN_FIELDS = [
    "example_id", "query_text", "song_id", "gold_title", "gold_artist",
    "accepted_song_ids", "condition", "writer_id", "reviewer_id",
    "review_status", "title_present", "artist_present", "variant_type",
    "ambiguity_type", "notes",
]
QUERY_FILES = {
    "train_source_en.jsonl": "train",
    "train_target_pool.jsonl": "train",
    "dev_synthetic.jsonl": "dev",
    "test_synthetic.jsonl": "test",
}
TEMPLATES = {
    "en": (
        "Play {title} by {artist}.",
        "I'd like to hear {title} by {artist}.",
        "Put on {title} by {artist}.",
        "Find {title} by {artist}.",
        "Could you play {title} by {artist}?",
    ),
    "es": (
        "Pon {title} de {artist}.",
        "Quiero escuchar {title} de {artist}.",
        "Reproduce {title} de {artist}.",
        "Busca {title} de {artist}.",
        "Me gustaría escuchar {title} de {artist}.",
    ),
}


class DataError(ValueError):
    """An actionable input, provenance, or API-contract failure."""


def object_value(value: object, context: str) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(k, str) for k in value):
        raise DataError(f"{context}: expected a JSON object with string keys")
    return dict(value)


def list_value(value: object, context: str) -> list[object]:
    if not isinstance(value, list):
        raise DataError(f"{context}: expected a JSON array")
    return list(value)


def text_value(value: object, context: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DataError(f"{context}: expected nonempty text")
    return value


def int_value(value: object, context: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise DataError(f"{context}: expected a nonnegative integer")
    return value


def mbid(value: object) -> str:
    text = text_value(value, "MBID")
    try:
        parsed = UUID(text)
    except ValueError as exc:
        raise DataError(f"Invalid MBID: {text}") from exc
    if str(parsed) != text.lower():
        raise DataError(f"MBID must be a hyphenated UUID: {text}")
    return str(parsed)


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def metadata_match_key(text: str) -> str:
    return normalized(text.translate(str.maketrans({
        "\u2018": "'", "\u2019": "'", "\u02bc": "'", "\u201c": '"', "\u201d": '"',
        "\u2010": "-", "\u2011": "-", "\u2013": "-", "\u2014": "-",
        "[": "(", "]": ")",
    })))


def folded(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", normalized(text))
    return "".join(c for c in decomposed if c.isalnum())


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stable_id(prefix: str, *parts: str) -> str:
    return prefix + digest(json.dumps(parts, ensure_ascii=False).encode("utf-8"))[:24]


def song_id(artist_id: str, title: str) -> str:
    return stable_id("CT-", artist_id, normalized(title))


def default_group(row: Row) -> str:
    return stable_id("GR-", row["primary_artist_mbid"], folded(row["title"]))


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def parse_json(text: str, context: str) -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise DataError(f"{context}: invalid JSON ({exc})") from exc


def read_json(path: Path) -> dict[str, object]:
    return object_value(parse_json(path.read_text(encoding="utf-8"), str(path)), str(path))


def read_csv(path: Path, fields: Sequence[str]) -> list[Row]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        header = reader.fieldnames or []
        if len(set(header)) != len(header) or not set(fields).issubset(header):
            raise DataError(f"{path}: missing required columns or duplicate headers: {fields}")
        rows: list[Row] = []
        for line, row in enumerate(reader, 2):
            if None in row or any(value is None for value in row.values()):
                raise DataError(f"{path}:{line}: incorrect number of CSV fields")
            rows.append({key: value for key, value in row.items()})
    if not rows:
        raise DataError(f"{path}: no data rows")
    return rows


def csv_text(rows: Sequence[Row], fields: Sequence[str]) -> str:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


def jsonl_text(rows: Sequence[dict[str, object]]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)


def read_jsonl(path: Path) -> list[dict[str, object]]:
    return [
        object_value(parse_json(line, f"{path}:{n}"), f"{path}:{n}")
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if line.strip()
    ]


def require_new_output(path: Path) -> None:
    if path.exists():
        raise DataError(f"Output already exists: {path}. Use a new versioned path; no files were overwritten.")


def save_bundle(out: Path, files: dict[str, str], manifest: dict[str, object],
                mutable_files: Sequence[str] = ()) -> None:
    require_new_output(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        **manifest,
        "schema_version": 1,
        "tool_version": VERSION,
        "tool_sha256": digest(Path(__file__).read_bytes()),
        "python_version": sys.version,
        "created_at_utc": utc_now(),
        "files_sha256": {
            name: digest(content.encode("utf-8"))
            for name, content in files.items() if name not in mutable_files
        },
        "mutable_files": list(mutable_files),
    }
    with tempfile.TemporaryDirectory(prefix=f".{out.name}-", dir=out.parent) as temp:
        stage = Path(temp)
        for name, content in {**files, "manifest.json": json_text(manifest)}.items():
            (stage / name).write_text(content, encoding="utf-8")
        require_new_output(out)
        stage.rename(out)


def verify_bundle(path: Path, kind: str) -> dict[str, object]:
    manifest = read_json(path / "manifest.json")
    if manifest.get("artifact_type") != kind or manifest.get("schema_version") != 1:
        raise DataError(f"{path}: expected a version-1 {kind} bundle")
    hashes = object_value(manifest.get("files_sha256"), "files_sha256")
    if not hashes:
        raise DataError(f"{path}: empty file manifest")
    for name, expected in hashes.items():
        if Path(name).name != name or name in {".", ".."}:
            raise DataError(f"Invalid manifest filename: {name}")
        if digest((path / name).read_bytes()) != expected:
            raise DataError(f"{path / name}: checksum mismatch; do not edit frozen outputs")
    return manifest


class MusicBrainzClient:
    def __init__(self, cache: Path, contact: str | None = None, offline: bool = False):
        if not offline:
            parsed = urlparse(contact or "")
            if parsed.scheme != "https" or not parsed.netloc or parsed.username or any(
                c.isspace() for c in contact or ""
            ):
                raise DataError("Online collection requires --contact with your real public HTTPS contact URL")
        self.cache = cache
        self.offline = offline
        self.user_agent = f"CrossTuneData/{VERSION} ({contact})"
        self.last_request: float | None = None
        self.requests: list[dict[str, object]] = []
        self.network_requests = 0
        self.cache_hits = 0

    def get(self, endpoint: str, params: dict[str, str] | None = None) -> dict[str, object]:
        url = f"{API}/{endpoint}?{urlencode(sorted({**(params or {}), 'fmt': 'json'}.items()))}"
        cache_file = self.cache / (digest(url.encode("utf-8")) + ".json")
        if cache_file.exists():
            envelope = read_json(cache_file)
            if envelope.get("url") != url:
                raise DataError(f"Cache URL mismatch: {cache_file}")
            self.cache_hits += 1
        else:
            if self.offline:
                raise DataError(f"Offline cache miss: {url}")
            payload = self._fetch(url)
            envelope = {"url": url, "retrieved_at_utc": utc_now(), "response": payload}
            self.cache.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache,
                                             delete=False, suffix=".tmp") as stream:
                temporary = Path(stream.name)
                try:
                    stream.write(json_text(envelope))
                    stream.flush()
                    temporary.replace(cache_file)
                finally:
                    temporary.unlink(missing_ok=True)
        response = object_value(envelope.get("response"), f"response from {url}")
        retrieved = text_value(envelope.get("retrieved_at_utc"), "retrieved_at_utc")
        self.requests.append({
            "url": url, "retrieved_at_utc": retrieved,
            "response_sha256": digest(json_text(response).encode("utf-8")),
        })
        return response

    def _fetch(self, url: str) -> dict[str, object]:
        for attempt in range(4):
            if self.last_request is not None:
                time.sleep(max(0.0, 1.1 - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            self.network_requests += 1
            delay = 2.0 ** (attempt + 1)
            try:
                request = Request(url, headers={"User-Agent": self.user_agent, "Accept": "application/json"})
                with urlopen(request, timeout=30) as response:
                    body = response.read().decode("utf-8")
                payload = object_value(parse_json(body, url), url)
                if "error" in payload:
                    raise DataError(f"MusicBrainz API error at {url}: {payload['error']}")
                return payload
            except HTTPError as exc:
                status = exc.code
                retry_after = exc.headers.get("Retry-After")
                exc.close()
                if status not in {429, 500, 502, 503, 504} or attempt == 3:
                    raise DataError(f"MusicBrainz HTTP {status}: {url}") from exc
                if retry_after:
                    try:
                        seconds = float(retry_after)
                    except ValueError:
                        try:
                            seconds = (
                                parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)
                            ).total_seconds()
                        except (TypeError, ValueError, OverflowError) as date_error:
                            raise DataError(f"Invalid Retry-After header: {retry_after}") from date_error
                    if not math.isfinite(seconds) or seconds > 120:
                        raise DataError(f"Server requests a longer wait ({retry_after}); retry collection later")
                    delay = max(delay, seconds)
                LOG.warning("event=api_retry status=%s attempt=%s delay=%s", status, attempt + 1, delay)
            except (URLError, TimeoutError, ConnectionError) as exc:
                if attempt == 3:
                    raise DataError(f"MusicBrainz network failure after 4 attempts: {url}: {exc}") from exc
                LOG.warning("event=api_retry attempt=%s error=%s", attempt + 1, exc)
            time.sleep(delay)
        raise AssertionError("unreachable")


def resolve_artist(client: MusicBrainzClient, seed: Row) -> Row:
    requested = text_value(seed["artist_name"], "artist_name")
    if seed["artist_mbid"].strip():
        artist = client.get(f"artist/{mbid(seed['artist_mbid'].strip())}")
        resolution = "supplied_mbid"
    else:
        escaped = re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", requested)
        payload = client.get("artist", {"query": f'artist:"{escaped}"', "limit": "100"})
        artists = [object_value(item, "artist result") for item in list_value(payload.get("artists"), "artists")]
        matches = [item for item in artists if normalized(str(item.get("name", ""))) == normalized(requested)]
        if int_value(payload.get("count"), "artist count") > 100 or len(matches) != 1:
            suggestions = "; ".join(
                f"{item.get('name')} [{item.get('id')}] {item.get('disambiguation', '')}"
                for item in artists[:10]
            )
            raise DataError(f"Ambiguous or missing exact artist '{requested}'. Set artist_mbid explicitly. {suggestions}")
        artist = matches[0]
        resolution = "unique_exact_search_name_not_human_review"
    name = text_value(artist.get("name"), "resolved artist name")
    if normalized(name) != normalized(requested):
        raise DataError(f"Artist MBID resolves to '{name}', not '{requested}'; review the seed CSV")
    artist_id = mbid(artist.get("id"))
    return {
        "artist_name": name, "artist_mbid": artist_id,
        "sampling_group": text_value(seed["sampling_group"], "sampling_group"),
        "resolution_method": resolution,
        "source_url": f"https://musicbrainz.org/artist/{artist_id}",
    }


def recording_pool(client: MusicBrainzClient, artist: Row, max_pages: int, seed: int
                   ) -> tuple[list[Row], dict[str, object]]:
    artist_id = artist["artist_mbid"]
    params = {"artist": artist_id, "inc": "artist-credits", "limit": "100", "offset": "0"}
    first = client.get("recording", params)
    count = int_value(first.get("recording-count"), "recording-count")
    page_count = math.ceil(count / 100)
    rng = random.Random(f"{seed}:{artist_id}:pages")
    page_indices = sorted(rng.sample(range(page_count), min(max_pages, page_count)))
    pairs: dict[str, Row] = {}
    recordings: dict[str, list[dict[str, object]]] = defaultdict(list)
    credits: dict[str, set[str]] = defaultdict(set)
    seen_recordings: set[str] = set()
    skipped: Counter[str] = Counter()
    for page in page_indices:
        payload = first if page == 0 else client.get("recording", {**params, "offset": str(page * 100)})
        if (payload.get("recording-count") != count
                or payload.get("recording-offset") != page * 100):
            raise DataError(f"Pagination changed for {artist['artist_name']}; retry with a fresh cache directory")
        items = list_value(payload.get("recordings"), "recordings")
        if len(items) != min(100, count - page * 100):
            raise DataError(f"Incomplete recording page for {artist['artist_name']} at offset {page * 100}")
        for item in items:
            record = object_value(item, "recording")
            recording_id = mbid(record.get("id"))
            if recording_id in seen_recordings:
                raise DataError(f"Repeated recording across API pages: {recording_id}")
            seen_recordings.add(recording_id)
            if record.get("video") is True:
                skipped["video"] += 1
                continue
            artist_credit = [
                object_value(entry, "artist credit")
                for entry in list_value(record.get("artist-credit"), "artist-credit")
            ]
            if not artist_credit:
                raise DataError(f"Missing artist credits for recording {recording_id}")
            primary = object_value(artist_credit[0].get("artist"), "primary artist")
            if mbid(primary.get("id")) != artist_id:
                skipped["not_first_credited_artist"] += 1
                continue
            title = text_value(record.get("title"), f"title of {recording_id}")
            full_credit = "".join(
                text_value(entry.get("name"), "credited artist name") + str(entry.get("joinphrase", ""))
                for entry in artist_credit
            )
            pair_id = song_id(artist_id, title)
            if pair_id not in pairs:
                pairs[pair_id] = {
                    "song_id": pair_id, "title": title, "primary_artist": artist["artist_name"],
                    "primary_artist_mbid": artist_id, "sampling_group": artist["sampling_group"],
                    "metadata_license": "CC0-1.0",
                    "metadata_source_url": f"https://musicbrainz.org/recording/{recording_id}",
                }
            credits[pair_id].add(full_credit)
            recordings[pair_id].append({
                "mbid": recording_id, "title": title, "artist_credit": full_credit,
                "disambiguation": record.get("disambiguation", ""),
            })
    for pair_id, row in pairs.items():
        row["artist_credits_json"] = json.dumps(sorted(credits[pair_id]), ensure_ascii=False)
        row["recording_candidates_json"] = json.dumps(
            sorted(recordings[pair_id], key=lambda r: str(r["mbid"])), ensure_ascii=False
        )
    return list(pairs.values()), {
        "artist_mbid": artist_id, "artist_name": artist["artist_name"],
        "api_recording_count": count, "sampled_page_indices": page_indices,
        "all_pages_fetched": len(page_indices) == page_count,
        "eligible_pair_pool": len(pairs), "skipped_recordings": dict(skipped),
    }


def check_catalog(rows: list[Row], final: bool = False) -> dict[str, Row]:
    by_id: dict[str, Row] = {}
    folded_groups: dict[str, str] = {}
    group_splits: dict[str, str] = {}
    recording_owners: dict[str, str] = {}
    for row in rows:
        artist_id = mbid(row["primary_artist_mbid"])
        text_value(row["primary_artist"], "primary_artist")
        title = text_value(row["title"], "title")
        key = row["song_id"]
        if key in by_id or key != song_id(artist_id, title):
            raise DataError(f"Duplicate or invalid artist-title pair ID: {key}")
        if row["metadata_license"] != "CC0-1.0":
            raise DataError(f"{key}: this collector supports only MusicBrainz core metadata")
        recordings = list_value(parse_json(row["recording_candidates_json"], key), "recording candidates")
        if not recordings:
            raise DataError(f"{key}: missing recording provenance")
        recording_ids = set()
        for item in recordings:
            record = object_value(item, key)
            recording_id = mbid(record.get("mbid"))
            if recording_id in recording_owners:
                raise DataError(f"Recording appears more than once: {recording_id}")
            recording_owners[recording_id] = key
            recording_ids.add(recording_id)
            if normalized(text_value(record.get("title"), "recording title")) != normalized(title):
                raise DataError(f"{key}: recording candidate title conflicts with artist-title identity")
        if row["metadata_source_url"] not in {
            f"https://musicbrainz.org/recording/{recording_id}" for recording_id in recording_ids
        }:
            raise DataError(f"{key}: source URL does not match recording provenance")
        credit_values = list_value(parse_json(row["artist_credits_json"], key), "artist credits")
        if not credit_values or any(not isinstance(credit, str) or not credit for credit in credit_values):
            raise DataError(f"{key}: invalid full artist credits")
        if final:
            group = text_value(row["split_group_id"], "split_group_id")
            split = row["split"]
            if row["title_language"] not in {"en", "es"} or split not in {"train", "dev", "test"}:
                raise DataError(f"{key}: invalid reviewed language or split")
            text_value(row["reviewer_id"], "reviewer_id")
            collision_key = default_group(row)
            if collision_key in folded_groups and folded_groups[collision_key] != group:
                raise DataError(f"{key}: accent/punctuation variants must share a split_group_id")
            folded_groups[collision_key] = group
            if group in group_splits and group_splits[group] != split:
                raise DataError(f"Split leakage through group {group}")
            group_splits[group] = split
        by_id[key] = row
    if not by_id:
        raise DataError("Empty catalog")
    if final:
        reservations.family_members(by_id, {sid: r["split_group_id"] for sid, r in by_id.items()})
    return by_id


def collect(args: argparse.Namespace) -> None:
    require_new_output(args.out)
    if args.per_artist < 1 or args.max_pages < 1:
        raise DataError("--per-artist and --max-pages must be positive")
    seeds = read_csv(args.artists, ["artist_name", "artist_mbid", "sampling_group"])
    client = MusicBrainzClient(args.cache, args.contact, args.offline)
    artists: list[Row] = []
    seen_artists: set[str] = set()
    rows: list[Row] = []
    sampling: list[dict[str, object]] = []
    for seed in seeds:
        artist = resolve_artist(client, seed)
        if artist["artist_mbid"] in seen_artists:
            raise DataError(f"Duplicate seed artist: {artist['artist_name']}")
        seen_artists.add(artist["artist_mbid"])
        artists.append(artist)
        pool, details = recording_pool(client, artist, args.max_pages, args.seed)
        if len(pool) < args.per_artist:
            raise DataError(
                f"{artist['artist_name']}: only {len(pool)} eligible pairs, requested {args.per_artist}. "
                "Increase --max-pages, lower --per-artist, or revise seeds. Cached requests are reusable."
            )
        rng = random.Random(f"{args.seed}:{artist['artist_mbid']}:pairs")
        selected = rng.sample(sorted(pool, key=lambda row: row["song_id"]), args.per_artist)
        rows.extend(selected)
        sampling.append({**details, "selected_pairs": len(selected)})
        LOG.info("event=artist_collected artist=%r pairs=%s pool=%s all_pages=%s",
                 artist["artist_name"], len(selected), len(pool), details["all_pages_fetched"])
    rows.sort(key=lambda row: (normalized(row["primary_artist"]), normalized(row["title"])))
    check_catalog(rows)
    reviews = [{
        "song_id": row["song_id"], "title": row["title"], "primary_artist": row["primary_artist"],
        "title_language": "unknown", "review_status": "pending", "reviewer_id": "",
        "split_group_id": default_group(row), "review_notes": "",
    } for row in rows]
    files = {
        "catalog_candidates.csv": csv_text(rows, CATALOG_FIELDS),
        "catalog_review.csv": csv_text(reviews, REVIEW_FIELDS),
        "artists_resolved.csv": csv_text(artists, [
            "artist_name", "artist_mbid", "sampling_group", "resolution_method", "source_url",
        ]),
    }
    save_bundle(args.out, files, {
        "artifact_type": "collection", "seed": args.seed, "n_pairs": len(rows),
        "n_artists": len(artists), "seed_file_sha256": digest(args.artists.read_bytes()),
        "identity_granularity": "first-credited-artist/title pair; recording candidates are not recording-level gold",
        "title_language_status": "unknown until human review; sampling_group is not a language label",
        "sampling": sampling,
        "sampling_policy": "seeded browse-page sample, then seeded pair sample per artist; not uniform over all songs",
        "source_requests": client.requests,
        "network_requests": client.network_requests, "cache_hits": client.cache_hits,
        "metadata_license": "CC0-1.0; only exported core fields",
        "raw_cache_license": "not a redistributable dataset; search responses can contain supplementary data",
        "rights_source": "https://musicbrainz.org/doc/About/Data_License",
    }, mutable_files=["catalog_review.csv"])
    LOG.info("event=collection_saved path=%s pairs=%s review_status=pending", args.out, len(rows))


def reviewed_catalog(collection: Path, review_path: Path | None = None) -> list[Row]:
    verify_bundle(collection, "collection")
    candidates = read_csv(collection / "catalog_candidates.csv", CATALOG_FIELDS)
    by_id = check_catalog(candidates)
    reviews = read_csv(review_path or collection / "catalog_review.csv", REVIEW_FIELDS)
    seen: set[str] = set()
    approved: list[Row] = []
    statuses: Counter[str] = Counter()
    for review in reviews:
        key = review["song_id"]
        if key not in by_id or key in seen:
            raise DataError(f"Unknown or duplicate reviewed song ID: {key}")
        seen.add(key)
        candidate = by_id[key]
        if any(review[field] != candidate[field] for field in ("title", "primary_artist")):
            raise DataError(f"{key}: do not edit source title/artist in the review sheet; reject the candidate instead")
        status = review["review_status"]
        language = review["title_language"]
        if status not in {"pending", "approved", "rejected"} or language not in {"en", "es", "mixed", "unknown"}:
            raise DataError(f"{key}: invalid review status or title language")
        statuses[f"{status}/{language}"] += 1
        if status != "approved":
            continue
        text_value(review["reviewer_id"], f"{key} reviewer_id")
        text_value(review["split_group_id"], f"{key} split_group_id")
        if language in {"en", "es"}:
            approved.append({**candidate, **{
                field: review[field] for field in ("title_language", "reviewer_id", "split_group_id")
            }})
    if seen != set(by_id):
        raise DataError("Review sheet must retain every candidate; mark unwanted rows rejected, do not delete them")
    LOG.info("event=review_counts counts=%s", dict(sorted(statuses.items())))
    return approved


def select_balanced(rows: list[Row], size: int, seed: int) -> list[Row]:
    if size < 10 or size % 2:
        raise DataError("--size must be an even number of at least 10")
    selected: list[Row] = []
    for language in ("en", "es"):
        pool = [row for row in rows if row["title_language"] == language]
        if len(pool) < size // 2:
            raise DataError(
                f"Need {size // 2} approved {language} titles, found {len(pool)}. "
                "Complete real review, collect more candidates, or explicitly reduce --size."
            )
        buckets: dict[str, list[Row]] = defaultdict(list)
        for row in sorted(pool, key=lambda row: row["song_id"]):
            buckets[row["primary_artist_mbid"]].append(row)
        if len(buckets) < 2:
            raise DataError(f"Need at least two artists with reviewed {language} titles")
        rng = random.Random(f"{seed}:{language}:balanced")
        artist_ids = sorted(buckets)
        rng.shuffle(artist_ids)
        for artist_id in artist_ids:
            rng.shuffle(buckets[artist_id])
        language_rows: list[Row] = []
        while len(language_rows) < size // 2:
            for artist_id in artist_ids:
                if buckets[artist_id]:
                    language_rows.append(buckets[artist_id].pop())
                if len(language_rows) == size // 2:
                    break
        selected.extend(language_rows)
    return sorted(selected, key=lambda row: row["song_id"])


def assign_splits(rows: list[Row], seed: int) -> list[Row]:
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        groups[row["split_group_id"]].append(row)
    strata: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for group, members in groups.items():
        strata[tuple(sorted({row["title_language"] for row in members}))].append(group)
    assignment: dict[str, str] = {}
    for languages, group_ids in sorted(strata.items()):
        group_ids.sort()
        random.Random(f"{seed}:{languages}:split").shuffle(group_ids)
        n = len(group_ids)
        n_dev = max(1, n // 5) if n >= 3 else 0
        n_test = max(1, n // 5) if n >= 3 else 0
        for i, group in enumerate(group_ids):
            assignment[group] = "test" if i < n_test else "dev" if i < n_test + n_dev else "train"
    result = [{**row, "split": assignment[row["split_group_id"]]} for row in rows]
    for language in ("en", "es"):
        for split in ("train", "dev", "test"):
            if not any(row["title_language"] == language and row["split"] == split for row in result):
                raise DataError(f"No {language} songs in {split}; need more independent reviewed song groups")
    check_catalog(result, final=True)
    return result


def render_query(template: str, title: str, artist: str) -> tuple[str, int, int, int, int]:
    prefix, rest = template.split("{title}")
    middle, suffix = rest.split("{artist}")
    title_start = len(prefix)
    title_end = title_start + len(title)
    artist_start = title_end + len(middle)
    artist_end = artist_start + len(artist)
    return prefix + title + middle + artist + suffix, title_start, title_end, artist_start, artist_end


def synthetic_queries(catalog: list[Row]) -> dict[str, list[dict[str, object]]]:
    outputs: dict[str, list[dict[str, object]]] = {name: [] for name in QUERY_FILES}
    for row in catalog:
        for condition, (command_language, title_language) in CONDITIONS.items():
            if row["title_language"] != title_language:
                continue
            for index, template in enumerate(TEMPLATES[command_language]):
                query, start, end, artist_start, artist_end = render_query(
                    template, row["title"], row["primary_artist"]
                )
                template_id = f"{command_language}-{index + 1:02d}"
                record: dict[str, object] = {
                    "example_id": stable_id("SYN-", row["song_id"], condition, template_id, query),
                    "query_text": query, "song_id": row["song_id"],
                    "accepted_song_ids": [row["song_id"]], "condition": condition,
                    "command_language": command_language, "title_language": title_language,
                    "split": row["split"], "split_group_id": row["split_group_id"],
                    "source_type": "synthetic_template", "template_id": template_id,
                    "review_status": "not_human_authored", "is_real_asr_output": False,
                    "title_start": start, "title_end": end,
                    "artist_start": artist_start, "artist_end": artist_end,
                }
                if row["split"] == "train":
                    filename = "train_source_en.jsonl" if condition == "EN_cmd_EN_title" else "train_target_pool.jsonl"
                else:
                    filename = f"{row['split']}_synthetic.jsonl"
                outputs[filename].append(record)
    return outputs


def human_template(catalog: list[Row]) -> list[Row]:
    return [{
        **{field: "" for field in HUMAN_FIELDS},
        "example_id": stable_id("HUM-", row["song_id"], condition),
        "song_id": row["song_id"], "gold_title": row["title"], "gold_artist": row["primary_artist"],
        "accepted_song_ids": json.dumps([row["song_id"]]),
        "condition": condition, "review_status": "pending",
    } for row in catalog if row["split"] == "test"
        for condition, (_, title_language) in CONDITIONS.items() if title_language == row["title_language"]]


def check_queries(catalog: list[Row], outputs: dict[str, list[dict[str, object]]]) -> dict[str, int]:
    by_id = check_catalog(catalog, final=True)
    seen_ids: set[str] = set()
    seen_queries: set[str] = set()
    counts: dict[str, int] = {}
    for filename, records in outputs.items():
        if filename not in QUERY_FILES or not records:
            raise DataError(f"Missing or unknown query partition: {filename}")
        for record in records:
            key = text_value(record.get("song_id"), "query song_id")
            if key not in by_id:
                raise DataError(f"Query refers to nonexistent catalog ID: {key}")
            row = by_id[key]
            example_id = text_value(record.get("example_id"), "example_id")
            query = text_value(record.get("query_text"), "query_text")
            if example_id in seen_ids or normalized(query) in seen_queries:
                raise DataError(f"Duplicate example ID or normalized query: {example_id}")
            seen_ids.add(example_id)
            seen_queries.add(normalized(query))
            condition = text_value(record.get("condition"), "condition")
            expected_languages = (record.get("command_language"), record.get("title_language"))
            if (condition not in CONDITIONS or CONDITIONS[condition] != expected_languages
                    or record.get("title_language") != row["title_language"]):
                raise DataError(f"{example_id}: inconsistent language condition")
            if (record.get("split") != QUERY_FILES[filename] or record.get("split") != row["split"]
                    or record.get("split_group_id") != row["split_group_id"]):
                raise DataError(f"{example_id}: query/song split leakage")
            is_source = condition == "EN_cmd_EN_title"
            if row["split"] == "train" and (filename == "train_source_en.jsonl") != is_source:
                raise DataError(f"{example_id}: target exposure in source training or source in target pool")
            if (record.get("source_type") != "synthetic_template"
                    or record.get("review_status") != "not_human_authored"
                    or record.get("is_real_asr_output") is not False
                    or record.get("accepted_song_ids") != [key]):
                raise DataError(f"{example_id}: invalid synthetic provenance or gold")
            for field, expected in (("title", row["title"]), ("artist", row["primary_artist"])):
                start = int_value(record.get(f"{field}_start"), f"{field}_start")
                end = int_value(record.get(f"{field}_end"), f"{field}_end")
                if not 0 <= start < end <= len(query) or query[start:end] != expected:
                    raise DataError(f"{example_id}: invalid Unicode character offsets for {field}")
        counts[filename] = len(records)
    if set(outputs) != set(QUERY_FILES):
        raise DataError("Missing query partitions")
    return counts


def check_association_records(rows: list[Row], catalog: list[Row],
                              evidence_rows: list[dict[str, object]]) -> dict[str, Row]:
    by_id = {row["song_id"]: row for row in rows}
    if len(by_id) != len(rows) or set(by_id) != {row["song_id"] for row in catalog}:
        raise DataError("Independent audit must cover each source song ID exactly once")
    evidence = {text_value(row.get("evidence_id"), "evidence_id"): row for row in evidence_rows}
    if len(evidence) != len(evidence_rows):
        raise DataError("Duplicate independent evidence ID")
    for candidate in catalog:
        row = by_id[candidate["song_id"]]
        if any(row[key] != candidate[key] for key in ("title", "primary_artist", "primary_artist_mbid")):
            raise DataError(f"{row['song_id']}: audit identity differs from original metadata")
        if row["association_status"] != "corroborated_exact":
            continue
        ids = list_value(parse_json(row["evidence_ids_json"], "evidence_ids_json"), "evidence IDs")
        if not ids:
            raise DataError(f"{row['song_id']}: positive claim without evidence")
        for evidence_id in ids:
            key = text_value(evidence_id, "evidence_id")
            if key not in evidence:
                raise DataError(f"Missing evidence record: {key}")
            match = evidence[key]
            if (metadata_match_key(text_value(match.get("title"), "evidence title"))
                    != metadata_match_key(row["title"])
                    or str(match.get("apple_artist_id")) != row["apple_artist_id"]):
                raise DataError(f"{row['song_id']}: evidence does not support exact title/version and artist")
            for field in ("track_url", "request_url", "response_sha256", "retrieved_at_utc"):
                text_value(match.get(field), f"evidence {field}")
            try:
                released = datetime.fromisoformat(text_value(match.get("release_date_utc"), "evidence release_date_utc"))
                retrieved = datetime.fromisoformat(text_value(match.get("retrieved_at_utc"), "evidence retrieved_at_utc"))
            except ValueError as exc:
                raise DataError(f"{row['song_id']}: missing/invalid release-date evidence; regenerate the audit") from exc
            if released.tzinfo is None or retrieved.tzinfo is None or released > retrieved:
                raise DataError(f"{row['song_id']}: source listing does not establish release before the audit snapshot")
    return by_id


def load_association_audit(path: Path, collection: Path, catalog: list[Row]) -> dict[str, Row]:
    manifest = verify_bundle(path, "association_audit")
    if (manifest.get("catalog_sha256") != digest((collection / "catalog_candidates.csv").read_bytes())
            or manifest.get("collection_manifest_sha256") != digest((collection / "manifest.json").read_bytes())):
        raise DataError("Independent audit belongs to a different source collection")
    return check_association_records(
        read_csv(path / "association_audit.csv", ASSOCIATION_FIELDS),
        catalog, read_jsonl(path / "evidence.jsonl"),
    )


def build(args: argparse.Namespace) -> None:
    require_new_output(args.out)
    review_path = args.review or args.collection / "catalog_review.csv"
    approved = reviewed_catalog(args.collection, review_path)
    association_rows: dict[str, Row] = {}
    if args.audit:
        source_catalog = read_csv(args.collection / "catalog_candidates.csv", CATALOG_FIELDS)
        association_rows = load_association_audit(args.audit, args.collection, source_catalog)
        eligible = {
            key for key, row in association_rows.items()
            if row["association_status"] == "corroborated_exact" and row["eligibility_status"] == "metadata_candidate"
        }
        before = len(approved)
        approved = [row for row in approved if row["song_id"] in eligible]
        LOG.info("event=independent_evidence_gate approved_before=%s approved_corroborated=%s",
                 before, len(approved))
    catalog = assign_splits(select_balanced(approved, args.size, args.seed), args.seed)
    outputs = synthetic_queries(catalog)
    counts = check_queries(catalog, outputs)
    files = {"catalog.csv": csv_text(catalog, FINAL_FIELDS)}
    files.update({name: jsonl_text(records) for name, records in outputs.items()})
    files["human_test_template.csv"] = csv_text(human_template(catalog), HUMAN_FIELDS)
    if args.audit:
        selected_evidence = [association_rows[row["song_id"]] for row in catalog]
        evidence_ids = {
            text_value(key, "evidence ID")
            for row in selected_evidence
            for key in list_value(parse_json(row["evidence_ids_json"], "evidence IDs"), "evidence IDs")
        }
        files["catalog_evidence.csv"] = csv_text(selected_evidence, ASSOCIATION_FIELDS)
        files["catalog_evidence.jsonl"] = jsonl_text([
            record for record in read_jsonl(args.audit / "evidence.jsonl")
            if record["evidence_id"] in evidence_ids
        ])
    save_bundle(args.out, files, {
        "artifact_type": "dataset", "seed": args.seed, "n_catalog_pairs": len(catalog),
        "n_queries": counts,
        "catalog_counts": dict(sorted(Counter(
            f"{row['title_language']}/{row['split']}" for row in catalog
        ).items())),
        "collection_manifest_sha256": digest((args.collection / "manifest.json").read_bytes()),
        "review_sheet_sha256": digest(review_path.read_bytes()),
        "independent_association_audit_sha256": digest((args.audit / "manifest.json").read_bytes()) if args.audit else None,
        "independent_evidence_rights": "Apple evidence is not CC0; review before redistribution" if args.audit else "not included",
        "selection_policy": "equal EN/ES title totals; seeded round-robin across artists",
        "split_policy": "approximately 60/20/20 by song group, stratified by group title languages; not artist-disjoint",
        "source_training_condition": "EN_cmd_EN_title",
        "target_training_conditions": ["EN_cmd_ES_title", "ES_cmd_ES_title"],
        "candidate_policy": "entire frozen catalog available to every method, including test-song metadata",
        "template_overlap": "same templates across splits; synthetic test is for smoke tests, NOT independent evaluation",
        "human_test_status": "NOT COLLECTED; template has blank query/author/reviewer fields",
        "identity_granularity": "artist-title pair; no recording-level gold verification",
        "metadata_license": "CC0-1.0",
        "query_release_license": "not assigned; review before redistribution",
    })
    LOG.info("event=dataset_saved path=%s catalog_pairs=%s queries=%s human_test=not_collected",
             args.out, len(catalog), counts)


def validate_dataset(path: Path) -> tuple[list[Row], dict[str, list[dict[str, object]]]]:
    manifest = verify_bundle(path, "dataset")
    expected = {"catalog.csv", "human_test_template.csv", *QUERY_FILES}
    if manifest.get("independent_association_audit_sha256"):
        expected.update({"catalog_evidence.csv", "catalog_evidence.jsonl"})
    if set(object_value(manifest.get("files_sha256"), "files_sha256")) != expected:
        raise DataError("Dataset manifest does not describe the required output files")
    catalog = read_csv(path / "catalog.csv", FINAL_FIELDS)
    outputs = {name: read_jsonl(path / name) for name in QUERY_FILES}
    counts = check_queries(catalog, outputs)
    if manifest.get("n_catalog_pairs") != len(catalog) or manifest.get("n_queries") != counts:
        raise DataError("Dataset counts disagree with manifest")
    if manifest.get("independent_association_audit_sha256"):
        evidence = check_association_records(
            read_csv(path / "catalog_evidence.csv", ASSOCIATION_FIELDS),
            catalog, read_jsonl(path / "catalog_evidence.jsonl"),
        )
        if any(row["association_status"] != "corroborated_exact" or row["eligibility_status"] != "metadata_candidate"
               for row in evidence.values()):
            raise DataError("Final catalog includes an uncorroborated or excluded association")
    return catalog, outputs


def import_gold(args: argparse.Namespace) -> None:
    require_new_output(args.out)
    catalog, outputs = validate_dataset(args.dataset)
    by_id = {row["song_id"]: row for row in catalog}
    reserved = reservations.family_members(by_id, {sid: r["split_group_id"] for sid, r in by_id.items()})
    generated = {
        normalized(text_value(record["query_text"], "query_text"))
        for records in outputs.values() for record in records
    }
    seen_queries: set[str] = set()
    seen_ids: set[str] = set()
    records: list[dict[str, object]] = []
    for row in read_csv(args.input, HUMAN_FIELDS):
        key = row["song_id"]
        if key not in by_id or by_id[key]["split"] != "test":
            raise DataError(f"{key}: human test gold must belong to held-out test songs")
        gold = by_id[key]
        if row["gold_title"] != gold["title"] or row["gold_artist"] != gold["primary_artist"]:
            raise DataError(f"{key}: human annotation metadata disagrees with frozen catalog")
        query = text_value(row["query_text"], "human query_text")
        example_id = text_value(row["example_id"], "human example_id")
        if example_id in seen_ids or normalized(query) in seen_queries or normalized(query) in generated:
            raise DataError(f"{example_id}: duplicate ID/query or exact normalized copy of a generated example")
        seen_ids.add(example_id)
        seen_queries.add(normalized(query))
        writer = text_value(row["writer_id"], "writer_id")
        reviewer = text_value(row["reviewer_id"], "reviewer_id")
        if row["review_status"] != "approved" or normalized(writer) == normalized(reviewer):
            raise DataError(f"{example_id}: needs declared independent author/reviewer and approved status")
        condition = row["condition"]
        if condition not in CONDITIONS or CONDITIONS[condition][1] != gold["title_language"]:
            raise DataError(f"{example_id}: condition disagrees with reviewed title language")
        accepted = list_value(parse_json(row["accepted_song_ids"], "accepted_song_ids"), "accepted_song_ids")
        if (not accepted or not all(isinstance(value, str) and value in by_id for value in accepted)
                or key not in accepted or len(set(accepted)) != len(accepted)):
            raise DataError(f"{example_id}: invalid accepted gold IDs")
        reservations.check_request(example_id, reservations.fingerprint(query), "test", accepted, reserved)
        for accepted_id in accepted:
            accepted_key = text_value(accepted_id, "accepted ID")
            if (by_id[accepted_key]["split"] != "test"
                    or by_id[accepted_key]["title_language"] != gold["title_language"]):
                raise DataError(f"{example_id}: accepted gold crosses a held-out split or title-language condition")
        if row["title_present"] not in {"exact", "partial", "absent"} or row["artist_present"] not in {"yes", "no"}:
            raise DataError(f"{example_id}: complete title_present and artist_present subgroup tags")
        text_value(row["variant_type"], "variant_type")
        text_value(row["ambiguity_type"], "ambiguity_type")
        records.append({
            **row, "accepted_song_ids": accepted,
            "command_language": CONDITIONS[condition][0], "title_language": gold["title_language"],
            "split": "test", "split_group_id": gold["split_group_id"],
            "source_type": "human_authored_declared", "is_real_asr_output": False,
        })
    conditions = Counter(str(record["condition"]) for record in records)
    if set(conditions) != set(CONDITIONS):
        raise DataError("Human test must include all three language conditions")
    save_bundle(args.out, {"test_human.jsonl": jsonl_text(records)}, {
        "artifact_type": "human_gold", "n_queries": len(records), "condition_counts": dict(conditions),
        "n_unique_songs": len({str(record["song_id"]) for record in records}),
        "dataset_manifest_sha256": digest((args.dataset / "manifest.json").read_bytes()),
        "annotation_file_sha256": digest(args.input.read_bytes()),
        "provenance_caution": "Human authorship, language correctness and independent review are declarations, not software-verifiable facts",
        "release_license": "not assigned; review before redistribution",
    })
    LOG.info("event=human_gold_imported path=%s n=%s conditions=%s", args.out, len(records), dict(conditions))


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    collect_parser = commands.add_parser("collect", help="Collect metadata candidates; never assign title-language gold")
    collect_parser.add_argument("--artists", type=Path, default=Path(__file__).parent / "config/artists.csv")
    collect_parser.add_argument("--out", type=Path, required=True)
    collect_parser.add_argument("--cache", type=Path, default=Path("data/cache"))
    collect_parser.add_argument("--contact", help="Real public HTTPS contact URL sent to MusicBrainz in User-Agent")
    collect_parser.add_argument("--offline", action="store_true", help="Require every API response to exist in cache")
    collect_parser.add_argument("--per-artist", type=int, default=40)
    collect_parser.add_argument("--max-pages", type=int, default=5, help="Seeded sample of up to this many pages per artist")
    collect_parser.add_argument("--seed", type=int, default=3882026)
    collect_parser.set_defaults(run=collect)
    build_parser = commands.add_parser("build", help="Build balanced data only from approved title-language reviews")
    build_parser.add_argument("--collection", type=Path, required=True)
    build_parser.add_argument("--review", type=Path, help="Completed human review worksheet; defaults to the collection's sheet")
    build_parser.add_argument("--audit", type=Path, help="Require exact independent association evidence and export it with the dataset")
    build_parser.add_argument("--out", type=Path, required=True)
    build_parser.add_argument("--size", type=int, default=400)
    build_parser.add_argument("--seed", type=int, default=3882026)
    build_parser.set_defaults(run=build)
    validate_parser = commands.add_parser("validate", help="Check a frozen dataset's hashes, IDs, splits, queries and offsets")
    validate_parser.add_argument("--dataset", type=Path, required=True)
    validate_parser.set_defaults(run=lambda args: (
        validate_dataset(args.dataset), LOG.info("event=dataset_validated path=%s", args.dataset)
    ))
    gold_parser = commands.add_parser("import-gold", help="Validate and import independently authored/reviewed human test queries")
    gold_parser.add_argument("--dataset", type=Path, required=True)
    gold_parser.add_argument("--input", type=Path, required=True)
    gold_parser.add_argument("--out", type=Path, required=True)
    gold_parser.set_defaults(run=import_gold)
    return result


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parser().parse_args(argv)
    try:
        run: Callable[[argparse.Namespace], object] = args.run
        run(args)
    except (DataError, reservations.ReservationError, OSError, UnicodeError) as exc:
        LOG.error("event=failed message=%s", exc)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
