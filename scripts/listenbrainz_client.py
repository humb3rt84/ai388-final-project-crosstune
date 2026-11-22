"""Anonymous, read-only client for ListenBrainz recording popularity."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import ssl
import sys
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from http.client import IncompleteRead
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

ENDPOINT = "https://api.listenbrainz.org/1/popularity/recording"
USER_AGENT = "CrossTune-Popularity/1.0 ( https://github.com/humb3rt84 )"
BATCH_SIZE = 100
INTERVAL = 1.1
MAX_ATTEMPTS = 4
MAX_WAIT = 120
TIMEOUT = 25


@dataclass(frozen=True)
class Counts:
    users: int | None
    listens: int | None
    status: str

    @classmethod
    def returned(cls, users: int | None, listens: int | None) -> Counts:
        for count in (users, listens):
            if count is not None and (type(count) is not int or count < 0):
                raise ValueError("ListenBrainz count must be null or a nonnegative integer")
        if users is not None and listens is not None and users > listens:
            raise ValueError("more unique listeners than listens")
        if users is None and listens is None:
            status = "returned_null"
        elif users is None or listens is None:
            status = "partial_counts"
        else:
            status = "returned_counts"
        return cls(users, listens, status)


def parse_counts(body: bytes, requested: list[str]) -> dict[str, Counts]:
    """Join by recording ID, never by response position or truthiness of a count."""
    items = json.loads(body)
    if not isinstance(items, list):
        raise ValueError("ListenBrainz response must be a list")
    expected = set(requested)
    found = {}
    for item in items:
        if not isinstance(item, dict) or not {
            "recording_mbid", "total_user_count", "total_listen_count"
        } <= item.keys():
            raise ValueError("ListenBrainz row is missing required fields")
        mbid = item["recording_mbid"]
        if not isinstance(mbid, str) or mbid not in expected or mbid in found:
            raise ValueError("unexpected or duplicate recording_mbid in ListenBrainz response")
        found[mbid] = Counts.returned(item["total_user_count"], item["total_listen_count"])
    return {mbid: found.get(mbid, Counts(None, None, "not_returned")) for mbid in requested}


@dataclass(frozen=True)
class Observation:
    counts: Counts
    retrieved_at_utc: str
    response_sha256: str


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def batches(ids):
    unique = sorted(set(ids))
    for start in range(0, len(unique), BATCH_SIZE):
        yield unique[start:start + BATCH_SIZE]


def payload(ids: list[str]) -> bytes:
    if not 1 <= len(ids) <= BATCH_SIZE or len(set(ids)) != len(ids):
        raise ValueError("invalid recording batch size or duplicate MBID")
    if any(not isinstance(mid, str) or str(UUID(mid)) != mid for mid in ids):
        raise ValueError("only canonical public catalog recording MBIDs may be sent")
    return json.dumps({"recording_mbids": ids}, separators=(",", ":")).encode("ascii")


def header_wait(headers, status: int, epoch: float) -> float:
    retry = headers.get("Retry-After", "")
    if retry.isdecimal():
        wait = float(retry)
    else:
        try:
            wait = max(0.0, parsedate_to_datetime(retry).timestamp() - epoch)
        except (TypeError, ValueError, OverflowError):
            wait = 0.0
    if status == 429 or headers.get("X-RateLimit-Remaining") == "0":
        relative = headers.get("X-RateLimit-Reset-In", "")
        absolute = headers.get("X-RateLimit-Reset", "")
        if relative.isdecimal():
            wait = max(wait, float(relative))
        elif absolute.isdecimal():
            wait = max(wait, float(absolute) - epoch)
    return wait


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, opener=None, clock=time.monotonic, sleep=time.sleep):
        self.open = opener or build_opener(NoRedirect()).open
        self.clock, self.sleep = clock, sleep
        self.next_attempt = 0.0

    def defer(self, seconds: float) -> None:
        self.next_attempt = max(self.next_attempt, self.clock() + seconds)

    def fetch(self, ids: list[str]) -> bytes:
        req = Request(ENDPOINT, data=payload(ids), method="POST", headers={
            "Accept": "application/json", "Content-Type": "application/json", "User-Agent": USER_AGENT,
        })
        for number in range(1, MAX_ATTEMPTS + 1):
            wait = self.next_attempt - self.clock()
            if wait > MAX_WAIT:
                raise ValueError(f"ListenBrainz requests a {wait:.0f}s pause; stop and resume after it")
            if wait > 0:
                self.sleep(wait)
            self.defer(INTERVAL)
            try:
                with self.open(req, timeout=TIMEOUT) as response:
                    if response.status != 200:
                        raise ValueError(f"unexpected ListenBrainz HTTP {response.status}")
                    self.defer(header_wait(response.headers, response.status, time.time()))
                    return response.read()
            except HTTPError as exc:
                with closing(exc):
                    if exc.code not in {408, 429, 500, 502, 503, 504}:
                        raise ValueError(f"ListenBrainz HTTP {exc.code}; not retrying") from exc
                    self.defer(header_wait(exc.headers, exc.code, time.time()))
                    reason = f"HTTP {exc.code}"
            except (URLError, TimeoutError, ConnectionError, IncompleteRead) as exc:
                if isinstance(getattr(exc, "reason", None), ssl.SSLCertVerificationError):
                    raise ValueError("ListenBrainz TLS certificate verification failed") from exc
                reason = str(exc)
            if number < MAX_ATTEMPTS:
                self.defer(2 ** (number - 1))
                print(f"Transient ListenBrainz failure ({reason}); retry {number + 1}/{MAX_ATTEMPTS}",
                      file=sys.stderr)
        raise ValueError(f"ListenBrainz unavailable after {MAX_ATTEMPTS} attempts: {reason}")


def check_timestamp(stamp: str) -> None:
    if datetime.fromisoformat(stamp).utcoffset() != timedelta(0):
        raise ValueError("expected UTC retrieval timestamp")


def collect_observations(ids, cache: Path, *, offline: bool, client=None) -> dict[str, Observation]:
    """Cache a validated 200 entity body and original timestamp in one transaction per batch."""
    if offline and not cache.is_file():
        raise ValueError("offline cache not found; no network requests made")
    if not offline:
        cache.parent.mkdir(parents=True, exist_ok=True)
        if client is None:
            client = Client()
    uri = cache.resolve().as_uri() + ("?mode=ro" if offline else "?mode=rwc")
    observations = {}
    with closing(sqlite3.connect(uri, uri=True)) as db:
        if not offline:
            db.execute("""CREATE TABLE IF NOT EXISTS batches (
                endpoint TEXT NOT NULL, request_sha TEXT NOT NULL, retrieved_at TEXT NOT NULL,
                body BLOB NOT NULL, response_sha TEXT NOT NULL, PRIMARY KEY(endpoint, request_sha))""")
        for batch in batches(ids):
            data = payload(batch)
            key = (ENDPOINT, sha256(data))
            saved = db.execute("SELECT retrieved_at, body, response_sha FROM batches "
                               "WHERE endpoint=? AND request_sha=?", key).fetchone()
            if saved is None:
                if offline:
                    raise ValueError(f"offline cache miss (request {key[1]}); no network requests made")
                body = client.fetch(batch)
                stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
                checksum = sha256(body)
            else:
                stamp, body, checksum = saved
                if sha256(body) != checksum:
                    raise ValueError(f"cache checksum mismatch (request {key[1]}); use a clean cache")
            check_timestamp(stamp)
            counts = parse_counts(body, batch)
            if saved is None:
                with db:
                    db.execute("INSERT INTO batches VALUES (?, ?, ?, ?, ?)", (*key, stamp, body, checksum))
            observations.update({mid: Observation(counts[mid], stamp, checksum) for mid in batch})
    return observations
