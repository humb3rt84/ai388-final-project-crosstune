"""Text-free split checks for the supervised CrossTune experiments."""

import csv
import hashlib
import io
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from prepare_data import CONDITIONS
from scripts import recording_reservations as reservations
from scripts.retrieval_baselines import normalize


SOURCE = "source_train"
TARGET = "target_train"
ROLES = (SOURCE, TARGET, "dev", "test")
ENGLISH = "EN_cmd_EN_title"
BUDGETS = (50, 200)
FORMAT = "crosstune-adaptation-lock-v2"
GOLD = {"example_id", "query_text", "condition", "accepted_song_ids"}
PROMPT = {"example_id", "query_text"}


def packed(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def checksum(value: object, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError(f"invalid SHA256: {field}")
    return value


def text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"missing, non-string or untrimmed {field}")
    return value


def accepted(value: object, candidates: set[str]) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ValueError("accepted_song_ids must be a nonempty JSON list")
    ids = [text(item, "accepted song ID") for item in value]
    if len(set(ids)) != len(ids) or not set(ids) <= candidates:
        raise ValueError("duplicate or out-of-catalog accepted_song_ids")
    return tuple(sorted(ids))


def csv_rows(data: bytes, fields: set[str], *, exact: bool):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    header = reader.fieldnames or []
    if (len(set(header)) != len(header) or not fields <= set(header)
            or (exact and set(header) != fields)):
        raise ValueError(f"invalid CSV header; expected {'only ' if exact else ''}{sorted(fields)}")
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f"ragged CSV row {reader.line_num}")
        yield row


def target_order(example_ids, seed: int) -> list[str]:
    """One permutation per seed. All budgets are prefixes, independent of file order."""
    def key(eid: str):
        return sha(f"target:{seed}:{eid}".encode()), eid

    return sorted(example_ids, key=key)


@dataclass
class Catalog:
    rows: dict[str, dict[str, str]]
    sha256: str

    @classmethod
    def read(cls, path: Path):
        data = path.read_bytes()
        rows = {}
        for row in csv_rows(data, {"song_id", "title", "primary_artist"}, exact=False):
            sid = text(row["song_id"], "song_id")
            if sid in rows or not row["title"].strip() or not row["primary_artist"].strip():
                raise ValueError(f"{sid}: duplicate song ID or blank catalog title/artist")
            rows[sid] = row
        if not rows:
            raise ValueError("empty candidate catalog")
        return cls(dict(sorted(rows.items())), sha(data))


def label_hash(condition, ids) -> str:
    return sha(packed([condition, sorted(ids)]))


def audit(catalog: Catalog, families: bytes, assignments: bytes, provenance: str,
          fictional: bool) -> tuple[dict, dict]:
    """Steward-only operation: consumes metadata, never request texts."""
    groups = {}
    for row in csv_rows(families, {"song_id", "split_group_id"}, exact=True):
        sid = text(row["song_id"], "song_id")
        if sid in groups:
            raise ValueError(f"{sid}: duplicate family mapping")
        groups[sid] = text(row["split_group_id"], "split_group_id")
    candidates = set(catalog.rows)
    if groups.keys() != candidates:
        raise ValueError("family manifest must cover the entire candidate catalog exactly")
    reserved = reservations.family_members(catalog.rows, groups)

    parts: dict[str, dict] = {role: {} for role in ROLES}
    counts = {role: Counter() for role in ROLES}
    seen_ids: set[str] = set()
    seen_texts: set[str] = set()
    family_role: dict[str, str] = {}
    languages: dict[str, str] = {}
    fields = (GOLD - {"query_text"}) | {
        "role", "review_status", "query_sha256", "normalized_query_sha256"}
    for row in csv_rows(assignments, fields, exact=True):
        eid = text(row["example_id"], "example_id")
        role, condition = row["role"], row["condition"]
        if role not in ROLES or condition not in CONDITIONS:
            raise ValueError(f"{eid}: unassigned role or unknown condition")
        if role in (SOURCE, TARGET) and (role == SOURCE) != (condition == ENGLISH):
            raise ValueError(f"{eid}: wrong source/target condition")
        if row["review_status"] != ("fictional" if fictional else "approved"):
            raise ValueError(f"{eid}: not approved for the declared role")
        hashes = {k: checksum(row[k], k) for k in ("query_sha256", "normalized_query_sha256")}
        if eid in seen_ids or hashes["normalized_query_sha256"] in seen_texts:
            raise ValueError(f"{eid}: duplicate example ID or normalized prompt fingerprint")
        seen_ids.add(eid)
        seen_texts.add(hashes["normalized_query_sha256"])
        ids = accepted(json.loads(row["accepted_song_ids"]), candidates)
        reservations.check_request(eid, hashes["normalized_query_sha256"], role, ids, reserved)
        for sid in ids:
            group = groups[sid]
            if family_role.setdefault(group, role) != role:
                raise ValueError(f"{eid}: accepted family {group} crosses split roles")
            song = catalog.rows[sid]
            language = CONDITIONS[condition][1]
            if (languages.setdefault(sid, language) != language
                    or song.get("title_language", language) != language
                    or song.get("review_status", "approved") != "approved"):
                raise ValueError(f"{eid}: inconsistent or unapproved title language for {sid}")
            split = "train" if role in (SOURCE, TARGET) else role
            if song.get("split", split) != split:
                raise ValueError(f"{eid}: accepted song conflicts with catalog split")
        if role in (SOURCE, TARGET):
            hashes["label_sha256"] = label_hash(condition, ids)
        parts[role][eid] = hashes
        counts[role][condition] += 1

    availability = {role: len(parts[role]) for role in ROLES}
    missing = [r for r in (SOURCE, "dev", "test") if not parts[r]]
    possible = {str(k): availability[TARGET] >= k for k in BUDGETS}
    planned = {SOURCE: {ENGLISH}, TARGET: set(CONDITIONS) - {ENGLISH},
               "dev": set(CONDITIONS), "test": set(CONDITIONS)}
    missing_conditions = {role: sorted(planned[role] - counts[role].keys()) for role in ROLES}
    full = not any(missing_conditions.values()) and all(possible.values())
    report = {"metadata_ready_for_full_design": full, "missing_required_roles": missing,
              "counts": availability, "conditions": counts, "target_budget_available": possible,
              "missing_conditions": missing_conditions,
              "accepted_family_counts": dict(Counter(family_role.values()))}
    lock = {"format": FORMAT, "data_kind": "fictional_fixture" if fictional else "reviewed",
            "reservation_policy_sha256": reservations.POLICY_SHA256,
            "provenance": text(provenance, "freeze provenance"), "catalog_sha256": catalog.sha256,
            "families_sha256": sha(families), "assignments_sha256": sha(assignments),
            "partitions": parts}
    return lock, report


def read_lock(path: Path, catalog: Catalog) -> tuple[dict, str]:
    raw = path.read_bytes()
    lock = json.loads(raw)
    if lock.get("format") != FORMAT or lock.get("reservation_policy_sha256") != reservations.POLICY_SHA256:
        raise ValueError("lock predates or differs from the reservation policy; rerun preflight or export")
    if lock["catalog_sha256"] != catalog.sha256:
        raise ValueError("catalog bytes differ from preflight")
    return lock, sha(raw)


def read_requests(path: Path, role: str, lock: dict, candidates: set[str],
                  selected: set[str] | None = None) -> dict[str, dict]:
    """Check one partition. Only selected training rows need labels; inference forbids them."""
    expected = lock["partitions"][role]
    required = set(expected) if selected is None else selected
    records = {}
    training = role in (SOURCE, TARGET)
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"{role} line {line_number}: not an object")
            eid = text(row["example_id"], "example_id")
            if eid in records or eid not in expected:
                raise ValueError(f"{eid}: duplicate or not assigned to {role}")
            if training and row.keys() != GOLD and (eid in required or row.keys() != PROMPT):
                raise ValueError(f"{eid}: expected four-field training gold or an unselected prompt")
            if not training and row.keys() != PROMPT:
                raise ValueError(f"{eid}: expected label-free prompts only")
            query = row["query_text"]
            if (not isinstance(query, str) or not normalize(query)
                    or sha(query.encode()) != expected[eid]["query_sha256"]
                    or sha(normalize(query).encode()) != expected[eid]["normalized_query_sha256"]):
                raise ValueError(f"{eid}: empty or changed prompt")
            if training and eid in required:
                ids = accepted(row["accepted_song_ids"], candidates)
                if label_hash(row["condition"], ids) != expected[eid]["label_sha256"]:
                    raise ValueError(f"{eid}: condition or accepted IDs differ from audited labels")
                records[eid] = row
            else:
                records[eid] = {"example_id": eid, "query_text": query}
    if not required or not required <= records.keys():
        raise ValueError(f"{role}: empty or incomplete frozen partition")
    return records


def query_set_sha256(records: dict[str, dict]) -> str:
    pairs = sorted((eid, row["query_text"]) for eid, row in records.items())
    return sha(packed(pairs))
