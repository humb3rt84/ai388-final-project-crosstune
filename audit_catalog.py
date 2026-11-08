#!/usr/bin/env python3
"""Corroborate MusicBrainz artist-title pairs against independent Apple listings."""

from __future__ import annotations

import argparse
import json
import logging
import re
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Sequence
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

import prepare_data as data


LOG = logging.getLogger("crosstune.audit")
APPLE_API = "https://itunes.apple.com"
AUDIT_FIELDS = [
    "song_id", "title", "primary_artist", "primary_artist_mbid",
    "association_status", "eligibility_status", "non_song_reason",
    "exact_matches", "apple_artist_id", "apple_track_id", "apple_title",
    "apple_artist", "apple_album", "apple_track_url", "evidence_ids_json",
    "near_matches_json", "attempted_request_urls_json", "source_errors_json",
    "musicbrainz_url", "title_language", "title_language_review_status",
    "vocal_language", "human_review_status",
]
CORROBORATED = "corroborated_exact"


class SourceUnavailable(data.DataError):
    """A failed source request, which is not evidence that a song is absent."""


def match_key(text: str) -> str:
    return data.metadata_match_key(text)


def non_song_reason(title: str, artist: str = "") -> str:
    bracketed = bool(re.fullmatch(r"\s*[\[<].*[\]>]\s*", title))
    description = match_key(title)
    if bracketed and re.search(
        r"\b(chat|chatting|banter|interview|applause|cheering|introduction|speech|talking|spoken)\b",
        description,
    ):
        return "explicit bracketed non-musical recording description; needs eligibility adjudication"
    if re.search(
        r"\bcommentary\b|\btrack by track\b|\bphone call\b|\bservice announcement\b|"
        r"\bbehind the scenes\b|^presentaci[oó]n de la banda\b|^taylor talks\b",
        description,
    ):
        return "explicit spoken/commentary or production-feature wording; needs eligibility adjudication"
    if artist:
        prefixes = {match_key(artist), match_key(artist.split()[0])}
        if any(description.startswith(prefix + " on ") or description.startswith(prefix + " and ")
               and " on " in description for prefix in prefixes):
            return "artist-on-track commentary naming pattern; needs eligibility adjudication"
    if description == "(untitled)":
        return "placeholder title cannot serve as a reviewed song entity"
    return ""


def positive_id(value: object, context: str) -> int:
    result = data.int_value(value, context)
    if result == 0:
        raise data.DataError(f"{context}: zero is not a valid catalog ID")
    return result


@dataclass(frozen=True)
class Response:
    url: str
    retrieved_at_utc: str
    payload: dict[str, object]
    response_sha256: str


class AppleClient:
    def __init__(self, cache: Path, offline: bool = False):
        self.cache = cache
        self.offline = offline
        self.last_request: float | None = None
        self.requests: dict[str, dict[str, object]] = {}
        self.network_requests = 0
        self.cache_hits = 0

    def get(self, endpoint: str, params: dict[str, str]) -> Response:
        if endpoint not in {"lookup", "search"}:
            raise data.DataError(f"Unsupported Apple endpoint: {endpoint}")
        url = f"{APPLE_API}/{endpoint}?{urlencode(sorted(params.items()))}"
        path = self.cache / (data.digest(url.encode("utf-8")) + ".json")
        if path.exists():
            saved = data.read_json(path)
            if saved.get("url") != url:
                raise data.DataError(f"Incorrect cached URL: {path}")
            self.cache_hits += 1
        else:
            if self.offline:
                raise SourceUnavailable(f"Offline Apple cache miss: {url}")
            payload = self._fetch(url)
            saved = {
                "url": url, "retrieved_at_utc": data.utc_now(), "payload": payload,
                "response_sha256": data.digest(data.json_text(payload).encode("utf-8")),
            }
            self.cache.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.cache,
                                             delete=False, suffix=".tmp") as stream:
                temporary = Path(stream.name)
                try:
                    stream.write(data.json_text(saved))
                    stream.flush()
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
        payload = data.object_value(saved.get("payload"), url)
        fingerprint = data.digest(data.json_text(payload).encode("utf-8"))
        if fingerprint != saved.get("response_sha256"):
            raise data.DataError(f"Corrupted Apple cache response: {path}")
        response = Response(url, data.text_value(saved.get("retrieved_at_utc"), url), payload, fingerprint)
        self.requests[url] = {
            "url": url, "retrieved_at_utc": response.retrieved_at_utc, "response_sha256": fingerprint,
        }
        return response

    def _fetch(self, url: str) -> dict[str, object]:
        for attempt in range(3):
            if self.last_request is not None:
                time.sleep(max(0.0, 3.2 - (time.monotonic() - self.last_request)))
            self.last_request = time.monotonic()
            self.network_requests += 1
            delay = 5.0 * (attempt + 1)
            try:
                request = Request(url, headers={
                    "User-Agent": "CrossTuneCatalogAudit/0.1", "Accept": "application/json",
                })
                with urlopen(request, timeout=30) as stream:
                    payload = data.object_value(data.parse_json(stream.read().decode("utf-8"), url), url)
                results = data.list_value(payload.get("results"), url)
                if data.int_value(payload.get("resultCount"), url) != len(results):
                    raise data.DataError(f"Inconsistent Apple resultCount: {url}")
                return payload
            except HTTPError as exc:
                code = exc.code
                retry_after = exc.headers.get("Retry-After")
                exc.close()
                if code not in {429, 500, 502, 503, 504} or attempt == 2:
                    raise SourceUnavailable(f"Apple HTTP {code}: {url}") from exc
                if retry_after:
                    if not retry_after.isdecimal() or int(retry_after) > 120:
                        raise SourceUnavailable(f"Apple requested Retry-After={retry_after}; retry later") from exc
                    delay = max(delay, float(retry_after))
                LOG.warning("event=apple_retry status=%s delay=%s url=%s", code, delay, url)
            except (URLError, TimeoutError, ConnectionError) as exc:
                if attempt == 2:
                    raise SourceUnavailable(f"Apple unavailable after three attempts: {url}: {exc}") from exc
                LOG.warning("event=apple_retry error=%s url=%s", exc, url)
            except (data.DataError, UnicodeError) as exc:
                raise SourceUnavailable(f"Invalid Apple response: {url}: {exc}") from exc
            time.sleep(delay)
        raise AssertionError("unreachable")


def apple_ids_from_relations(payload: dict[str, object]) -> set[int]:
    ids: set[int] = set()
    for relation in data.list_value(payload.get("relations"), "artist URL relations"):
        row = data.object_value(relation, "artist URL relation")
        resource = data.object_value(row.get("url"), "artist URL").get("resource")
        parsed = urlparse(data.text_value(resource, "artist URL resource"))
        if parsed.hostname not in {"music.apple.com", "itunes.apple.com"}:
            continue
        match = re.search(r"/artist/(?:[^/]+/)?(?:id)?(\d+)/?$", parsed.path)
        if match:
            ids.add(positive_id(int(match.group(1)), "linked Apple artist ID"))
    return ids


def artist_identity(response: Response, expected_id: int, expected_name: str) -> bool:
    for raw in data.list_value(response.payload.get("results"), "Apple results"):
        item = data.object_value(raw, "Apple artist")
        if item.get("wrapperType") == "artist" and item.get("artistId") == expected_id:
            return match_key(data.text_value(item.get("artistName"), "Apple artistName")) == match_key(expected_name)
    return False


def evidence_tracks(response: Response, artist_id: int) -> list[dict[str, object]]:
    tracks = []
    for raw in data.list_value(response.payload.get("results"), "Apple results"):
        item = data.object_value(raw, "Apple result")
        if (item.get("wrapperType") != "track" or item.get("kind") != "song"
                or item.get("artistId") != artist_id):
            continue
        title = data.text_value(item.get("trackName"), "Apple trackName")
        release_date = item.get("releaseDate")
        try:
            released = datetime.fromisoformat(data.text_value(release_date, "Apple releaseDate").replace("Z", "+00:00"))
            retrieved = datetime.fromisoformat(response.retrieved_at_utc)
        except ValueError as exc:
            LOG.warning("event=release_date_unverified title=%r reason=%s", title, exc)
            continue
        if released.tzinfo is None or retrieved.tzinfo is None or released > retrieved:
            LOG.warning("event=not_released_at_snapshot title=%r release_date=%s", title, release_date)
            continue
        track_url = data.text_value(item.get("trackViewUrl"), "Apple trackViewUrl")
        if urlparse(track_url).hostname not in {"music.apple.com", "itunes.apple.com"}:
            raise data.DataError(f"Unexpected Apple evidence URL: {track_url}")
        track_id = positive_id(item.get("trackId"), "Apple trackId")
        evidence_id = data.stable_id("EV-", response.response_sha256, str(track_id))
        tracks.append({
            "evidence_id": evidence_id, "apple_artist_id": artist_id,
            "apple_track_id": track_id, "title": title,
            "artist": data.text_value(item.get("artistName"), "Apple artistName"),
            "album": data.text_value(item.get("collectionName"), "Apple collectionName"),
            "track_url": track_url, "country": item.get("country", ""),
            "release_date_utc": released.isoformat(),
            "request_url": response.url, "retrieved_at_utc": response.retrieved_at_utc,
            "response_sha256": response.response_sha256,
        })
    return tracks


def classify(row: data.Row, tracks: Sequence[dict[str, object]], errors: Sequence[str]) -> tuple[str, list[dict[str, object]]]:
    exact = [track for track in tracks if match_key(str(track["title"])) == match_key(row["title"])]
    if exact:
        return CORROBORATED, exact
    if errors:
        return "source_unavailable", []
    return "not_corroborated", []


def audit(args: argparse.Namespace) -> None:
    data.require_new_output(args.out)
    data.verify_bundle(args.collection, "collection")
    catalog = data.read_csv(args.collection / "catalog_candidates.csv", data.CATALOG_FIELDS)
    data.check_catalog(catalog)
    mb = data.MusicBrainzClient(args.mb_cache, args.contact, args.offline)
    apple = AppleClient(args.apple_cache, args.offline)
    artist_rows: dict[str, list[data.Row]] = {}
    for row in catalog:
        artist_rows.setdefault(row["primary_artist_mbid"], []).append(row)
    audits: list[data.Row] = []
    evidence: dict[str, dict[str, object]] = {}
    mappings: list[dict[str, object]] = []
    for artist_mbid, rows in artist_rows.items():
        name = rows[0]["primary_artist"]
        LOG.info("event=artist_audit_started artist=%r pairs=%s", name, len(rows))
        artist_errors: list[str] = []
        artist_id = 0
        identity_verified = False
        artist_tracks: list[dict[str, object]] = []
        artist_urls: list[str] = []
        relations = mb.get(f"artist/{artist_mbid}", {"inc": "url-rels"})
        if data.normalized(data.text_value(relations.get("name"), "MusicBrainz artist name")) != data.normalized(name):
            raise data.DataError(f"Artist name changed for {artist_mbid}; resolve before auditing")
        cross_ids = apple_ids_from_relations(relations)
        if len(cross_ids) != 1:
            artist_errors.append(f"Need one unambiguous linked Apple artist ID, found {sorted(cross_ids)}")
        else:
            artist_id = next(iter(cross_ids))
            for country in args.countries:
                try:
                    response = apple.get("lookup", {
                        "id": str(artist_id), "entity": "song", "limit": "200", "country": country,
                    })
                except SourceUnavailable as exc:
                    LOG.error("event=artist_source_unavailable artist=%r error=%s", name, exc)
                    artist_errors.append(str(exc))
                    continue
                artist_urls.append(response.url)
                if not artist_identity(response, artist_id, name):
                    artist_errors.append(f"Apple artist identity/name not corroborated: {response.url}")
                    continue
                identity_verified = True
                artist_tracks.extend(evidence_tracks(response, artist_id))
        mappings.append({
            "musicbrainz_artist_mbid": artist_mbid, "artist_name": name,
            "apple_artist_id": artist_id or None,
            "cross_identifier_source": f"https://musicbrainz.org/artist/{artist_mbid}",
            "apple_profile_name_checked": identity_verified,
            "errors": artist_errors,
        })
        for row in rows:
            row_tracks = list(artist_tracks)
            errors = list(artist_errors)
            requests = list(artist_urls)
            excluded = non_song_reason(row["title"], name)
            status, exact = classify(row, row_tracks, errors)
            if not exact and not excluded and identity_verified and not args.batch_only:
                for country in [args.search_country]:
                    try:
                        response = apple.get("search", {
                            "term": f"{name} {row['title']}", "media": "music",
                            "entity": "song", "limit": "200", "country": country,
                        })
                    except SourceUnavailable as exc:
                        LOG.error("event=song_source_unavailable song_id=%s error=%s", row["song_id"], exc)
                        errors.append(str(exc))
                        continue
                    requests.append(response.url)
                    row_tracks.extend(evidence_tracks(response, artist_id))
                    status, exact = classify(row, row_tracks, errors)
                    if exact:
                        break
            status, exact = classify(row, row_tracks, errors)
            if excluded and not exact:
                status = "not_checked_non_song_candidate"
            exact = sorted(
                {str(track["evidence_id"]): track for track in exact}.values(),
                key=lambda track: (str(track["country"]), int(str(track["apple_track_id"]))),
            )
            for track in exact:
                evidence[str(track["evidence_id"])] = track
            near = []
            if not exact:
                scores = sorted((
                    (SequenceMatcher(None, match_key(row["title"]), match_key(str(track["title"]))).ratio(), track)
                    for track in row_tracks
                ), key=lambda pair: pair[0], reverse=True)
                seen_titles: set[str] = set()
                for score, track in scores:
                    title = str(track["title"])
                    if score < 0.65 or title in seen_titles:
                        continue
                    seen_titles.add(title)
                    near.append({
                        "title": title, "apple_track_url": track["track_url"],
                        "similarity_for_review_only": round(score, 4),
                    })
                    if len(near) == 3:
                        break
            best = exact[0] if exact else {}
            audits.append({
                "song_id": row["song_id"], "title": row["title"], "primary_artist": name,
                "primary_artist_mbid": artist_mbid, "association_status": status,
                "eligibility_status": "exclude_pending_adjudication" if excluded else (
                    "metadata_candidate" if exact else "hold_for_evidence"
                ),
                "non_song_reason": excluded, "exact_matches": str(len(exact)),
                "apple_artist_id": str(artist_id) if artist_id else "",
                "apple_track_id": str(best.get("apple_track_id", "")),
                "apple_title": str(best.get("title", "")), "apple_artist": str(best.get("artist", "")),
                "apple_album": str(best.get("album", "")), "apple_track_url": str(best.get("track_url", "")),
                "evidence_ids_json": json.dumps([track["evidence_id"] for track in exact]),
                "near_matches_json": json.dumps(near, ensure_ascii=False),
                "attempted_request_urls_json": json.dumps(requests),
                "source_errors_json": json.dumps(errors),
                "musicbrainz_url": row["metadata_source_url"],
                "title_language": "unknown", "title_language_review_status": "pending",
                "vocal_language": "not_assessed", "human_review_status": "pending",
            })
        artist_counts = Counter(row["association_status"] for row in audits if row["primary_artist"] == name)
        LOG.info("event=artist_audited artist=%r counts=%s total_rows=%s", name, dict(artist_counts), len(audits))
    by_id = {row["song_id"]: row for row in audits}
    if len(by_id) != len(catalog) or set(by_id) != {row["song_id"] for row in catalog}:
        raise data.DataError("Audit does not cover every input catalog row exactly once")
    confirmed = [
        row for row in audits if row["association_status"] == CORROBORATED
        and row["eligibility_status"] == "metadata_candidate"
    ]
    confirmed_ids = {row["song_id"] for row in confirmed}
    counts = dict(Counter(row["association_status"] for row in audits))
    files = {
        "association_audit.csv": data.csv_text(audits, AUDIT_FIELDS),
        "corroborated_metadata.csv": data.csv_text(confirmed, AUDIT_FIELDS),
        "corroborated_catalog.csv": data.csv_text(
            [row for row in catalog if row["song_id"] in confirmed_ids], data.CATALOG_FIELDS,
        ),
        "evidence.jsonl": data.jsonl_text(list(evidence.values())),
        "artist_identity_links.json": data.json_text(mappings),
    }
    data.save_bundle(args.out, files, {
        "artifact_type": "association_audit",
        "audit_protocol_version": 2,
        "audit_tool_sha256": data.digest(Path(__file__).read_bytes()),
        "collection_manifest_sha256": data.digest((args.collection / "manifest.json").read_bytes()),
        "catalog_sha256": data.digest((args.collection / "catalog_candidates.csv").read_bytes()),
        "n_input_pairs": len(catalog), "association_counts": counts,
        "n_corroborated_metadata_candidates": len(confirmed),
        "independent_source": "Apple iTunes Search API; distinct metadata publisher, not guaranteed independent upstream feeds",
        "countries": args.countries, "targeted_search_country": args.search_country,
        "batch_only": args.batch_only,
        "matching_policy": "same linked Apple artist ID and exact title after NFC/case/whitespace/typography normalization; accents and all version words retained",
        "release_policy": "Apple releaseDate must be parseable, timezone-aware and no later than the evidence retrieval timestamp; no audio/rights verification",
        "unmatched_policy": "lack of exact evidence is unresolved, not proof of an incorrect MusicBrainz association",
        "coverage_limitations": "storefront availability, 200-result caps, source errors, search indexing and metadata differences",
        "artist_identity_limitation": "cross-identifiers from MusicBrainz; Apple profile names checked; not independent human identity adjudication",
        "scientific_status": "metadata corroboration only; human language/eligibility review, alias grouping and independent query benchmark still required",
        "human_reviews_created": 0, "vocal_language_assessed": False,
        "apple_requests": list(apple.requests.values()), "musicbrainz_requests": mb.requests,
        "network_requests": {"apple": apple.network_requests, "musicbrainz": mb.network_requests},
        "cache_hits": {"apple": apple.cache_hits, "musicbrainz": mb.cache_hits},
        "source_rights": "Apple evidence is not CC0; keep this audit local pending terms/licensing review",
        "terms_url": "https://performance-partners.apple.com/search-api",
    })
    LOG.info("event=audit_saved path=%s n=%s counts=%s", args.out, len(audits), counts)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--collection", type=Path, required=True)
    result.add_argument("--out", type=Path, required=True)
    result.add_argument("--mb-cache", type=Path, default=Path("data/cache"))
    result.add_argument("--apple-cache", type=Path, default=Path("data/apple-cache"))
    result.add_argument("--contact", help="Real public HTTPS contact URL for MusicBrainz")
    result.add_argument("--countries", nargs="+", choices=("US", "ES", "GB"), default=["US", "ES"])
    result.add_argument("--search-country", choices=("US", "ES", "GB"), default="US",
                        help="Storefront for targeted searches after the multi-storefront batch lookup")
    result.add_argument("--offline", action="store_true")
    result.add_argument("--batch-only", action="store_true", help="Skip individual queries; report limited coverage explicitly")
    return result


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parser().parse_args(argv)
    try:
        audit(args)
    except (data.DataError, OSError, UnicodeError) as exc:
        LOG.error("event=audit_failed message=%s", exc)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
