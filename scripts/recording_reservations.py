"""Steward-side constraints from the named-remix review, never ranking features."""

import hashlib
import json
from functools import lru_cache
from pathlib import Path

from scripts.retrieval_baselines import normalize


POLICY = Path(__file__).resolve().parents[1] / "config/bruno-family-reservation.json"
POLICY_SHA256 = "48855d1a126afc9a00ff3c131ebd136ecc2d433ada68ee4f5858b120766b2f03"
WITHHELD = "withhold_pending_evaluation_reservation"
TRAIN = {"train", "source_train", "target_train"}


class ReservationError(ValueError):
    """An assignment or a supposedly independent request contradicts a recorded hold."""


@lru_cache(maxsize=1)
def _policy():
    raw = POLICY.read_bytes()
    if hashlib.sha256(raw).hexdigest() != POLICY_SHA256:
        raise ReservationError("reservation policy differs from its pinned digest")
    return json.loads(raw)


def fingerprint(query):
    return hashlib.sha256(normalize(query).encode("utf-8")).hexdigest()


def family_members(catalog, groups, splits=None):
    """Follow stable IDs/recordings and the supplied family map, not the song title."""
    policy = _policy()
    recordings = policy["recordings"]
    mbids = set(recordings.values())
    anchors = set()
    for sid, row in catalog.items():
        prefix = "https://musicbrainz.org/recording/"
        url = row.get("metadata_source_url") or ""
        mbid = (row.get("recording_mbid") or (url[len(prefix):] if url.startswith(prefix) else "")).lower()
        if sid in recordings:
            if mbid and mbid != recordings[sid]:
                raise ReservationError(f"{sid}: reserved recording identity changed")
            anchors.add(sid)
        elif mbid in mbids:
            anchors.add(sid)
    labels = {groups[sid] for sid in anchors}
    if policy["family_hint"] in groups.values():
        labels.add(policy["family_hint"])
    if len(labels) > 1:
        raise ReservationError("known reserved recordings must share one song family")
    members = {sid for sid, group in groups.items() if group in labels}
    # A distractor remains searchable. A declared training split is not an evaluation hold.
    declared = {
        split for sid in members
        if (split := (splits[sid] if splits is not None else catalog[sid].get("split")))
    }
    if declared & TRAIN or len(declared & {"dev", "test"}) > 1:
        raise ReservationError("reserved evaluation family has a training or conflicting split")
    return members


def check_request(eid, normalized_sha, role, ids, members, *, proposal=False):
    policy = _policy()
    withdrawn = policy["withdrawn_id_to_normalized_query_sha256"]
    if eid in withdrawn or normalized_sha in withdrawn.values():
        if not (proposal and role == WITHHELD):
            raise ReservationError(f"{eid}: withdrawn synthetic request cannot be assigned to {role}")
        if withdrawn.get(eid) != normalized_sha or list(ids) != [policy["named_recording_id"]]:
            raise ReservationError(f"{eid}: withheld request must preserve the reviewed text and named recording")
    if role in TRAIN and not members.isdisjoint(ids):
        raise ReservationError(f"{eid}: evaluation family is reserved against {role}")
