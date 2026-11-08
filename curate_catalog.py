#!/usr/bin/env python3
"""Join source corroboration and explicitly AI-authored title-language proposals."""

from __future__ import annotations

import argparse
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Sequence

import audit_catalog as audit
import prepare_data as data


LOG = logging.getLogger("crosstune.curation")
PROPOSAL_LEGEND = {"E": "en", "S": "es", "M": "mixed", "O": "other", "U": "unknown"}
ENRICHMENT_FIELDS = [
    "association_status", "eligibility_status", "non_song_reason", "apple_title", "apple_artist",
    "apple_track_url", "evidence_ids_json", "title_language_ai", "language_labeler",
    "language_notes", "split_group_suggestion", "vocal_language",
    "title_language", "review_status", "reviewer_id", "independent_evidence_terms",
]
VERSION_WORDS = re.compile(
    r"\b(remix|mix|mixed|edit|version|versión|live|instrumental|acoustic|acústic[ao]|"
    r"demo|acapella|a cappella|extended|slowed|reverb|remaster(?:ed)?|rework|bootleg|"
    r"dub|flip|vocal|nightcore|en vivo|tiny desk|club|transition|chopped|cns|"
    r"radio|session|sessions|soundcheck|isolated vocals)\b",
    re.IGNORECASE,
)


def load_proposals(path: Path, catalog_path: Path, catalog: list[data.Row]) -> dict[str, data.Row]:
    proposals = data.read_json(path)
    if (proposals.get("artifact_type") != "ai_title_language_proposals"
            or proposals.get("source_catalog_sha256") != data.digest(catalog_path.read_bytes())
            or proposals.get("n_source_rows") != len(catalog)):
        raise data.DataError("Title proposals do not match the exact source catalog and row count")
    if (proposals.get("labeler_type") != "AI_assistant"
            or proposals.get("human_review_status") != "pending"
            or proposals.get("legend") != PROPOSAL_LEGEND):
        raise data.DataError("Language proposals must declare AI provenance, pending human review and the fixed label legend")
    notes = data.object_value(proposals.get("row_notes"), "row_notes")
    labels: dict[int, str] = {}
    for raw in data.list_value(proposals.get("blocks"), "proposal blocks"):
        block = data.object_value(raw, "proposal block")
        first = audit.positive_id(block.get("first_row"), "first_row")
        last = audit.positive_id(block.get("last_row"), "last_row")
        sequence = data.text_value(block.get("labels"), "labels").split()
        if last < first or last > len(catalog) or len(sequence) != last - first + 1:
            raise data.DataError(f"Incorrect proposal block bounds/length: {first}-{last}")
        for index, code in enumerate(sequence, first):
            if index in labels or code not in PROPOSAL_LEGEND:
                raise data.DataError(f"Duplicate row or invalid language code at row {index}: {code}")
            labels[index] = PROPOSAL_LEGEND[code]
    if set(labels) != set(range(1, len(catalog) + 1)):
        raise data.DataError("Every source row needs exactly one explicit language proposal")
    for key, value in notes.items():
        if not key.isdecimal() or int(key) not in labels or not isinstance(value, str):
            raise data.DataError(f"Invalid language rationale row: {key}")
    return {
        row["song_id"]: {
            "title_language_ai": labels[index], "language_labeler": "AI_assistant_not_human",
            "language_notes": str(notes.get(str(index), "AI lexical-title assessment; requires human adjudication.")),
        } for index, row in enumerate(catalog, 1)
    }


def family_suggestion(row: data.Row) -> str:
    title = row["title"]
    # This proposes leakage groups, never changes titles or corroboration matches.
    while True:
        shorter = re.sub(
            r"\([^()]*\)|\[[^\[\]]*\]",
            lambda match: "" if VERSION_WORDS.search(match.group()) else match.group(),
            title,
        )
        if shorter == title:
            break
        title = shorter
    title = re.sub(r"\s+-\s+(?:sped.up|slowed.*|instrumental.*)$", "", title, flags=re.IGNORECASE)
    if not data.folded(title):
        title = row["title"]
    return data.stable_id("GR-", row["primary_artist_mbid"], data.folded(title))


def curate(args: argparse.Namespace) -> None:
    data.require_new_output(args.out)
    data.verify_bundle(args.collection, "collection")
    catalog_path = args.collection / "catalog_candidates.csv"
    catalog = data.read_csv(catalog_path, data.CATALOG_FIELDS)
    data.check_catalog(catalog)
    verified = data.load_association_audit(args.audit, args.collection, catalog)
    proposals = load_proposals(args.title_proposals, catalog_path, catalog)
    joined: list[data.Row] = []
    review_rows: list[data.Row] = []
    for candidate in catalog:
        source = verified[candidate["song_id"]]
        proposal = proposals[candidate["song_id"]]
        row = {
            **candidate,
            **{key: source[key] for key in (
                "association_status", "eligibility_status", "non_song_reason", "apple_title",
                "apple_artist", "apple_track_url", "evidence_ids_json",
            )},
            **proposal, "split_group_suggestion": family_suggestion(candidate),
            "vocal_language": "not_assessed",
            "title_language": "unknown", "review_status": "pending", "reviewer_id": "",
            "independent_evidence_terms": "Apple API terms apply; not CC0; review before redistribution",
        }
        joined.append(row)
        review_rows.append({
            **row, "split_group_id": row["split_group_suggestion"],
            "review_notes": "AI proposals and external evidence supplied; no human review has occurred.",
        })
    candidates = [
        row for row in joined if row["association_status"] == audit.CORROBORATED
        and row["eligibility_status"] == "metadata_candidate"
        and row["title_language_ai"] in {"en", "es"}
    ]
    candidate_ids = {row["song_id"] for row in candidates}
    unresolved = [row for row in joined if row["song_id"] not in candidate_ids]
    per_language = dict(Counter(row["title_language_ai"] for row in candidates))
    family_counts = {
        language: len({row["split_group_suggestion"] for row in candidates if row["title_language_ai"] == language})
        for language in ("en", "es")
    }
    readiness = {
        "status": "NOT_RESEARCH_READY",
        "original_rows_accounted_for": len(joined),
        "independent_association_counts": dict(Counter(row["association_status"] for row in joined)),
        "ai_title_language_counts_all_rows": dict(Counter(row["title_language_ai"] for row in joined)),
        "n_independently_corroborated_en_es_candidates": len(candidates),
        "candidate_language_counts_ai_not_gold": per_language,
        "candidate_song_family_counts_suggested": family_counts,
        "balanced_pair_upper_bound_before_human_review": 2 * min(per_language.get("en", 0), per_language.get("es", 0)),
        "human_reviews_created": 0, "human_test_queries_collected": 0,
        "vocal_language_assessed": False,
        "remaining_gates": [
            "Human adjudication of title language, exact edition/credit ambiguity and non-song eligibility.",
            "Review related-song family suggestions before song-disjoint splitting.",
            "Predefine source/target budgets and freeze catalog/splits.",
            "Independently author and review challenge queries; never tune on final test.",
            "Review source licenses before publishing evidence or annotations.",
        ],
        "limitations": [
            "Apple listings corroborate metadata; they are not audio listening or infallible ground truth.",
            "Unmatched rows are unresolved, not proven false.",
            "Language proposals are AI judgments, not independent human gold.",
            "Version grouping is a conservative suggestion, not verified musical-work identity.",
        ],
    }
    sample = []
    for language in ("en", "es"):
        preferred = [
            row for row in candidates if row["title_language_ai"] == language
            and "(" not in row["title"] and "[" not in row["title"] and "/" not in row["title"]
        ]
        artists: set[str] = set()
        for row in preferred:
            if row["primary_artist"] in artists:
                continue
            artists.add(row["primary_artist"])
            sample.append(row)
            if len(artists) == 3:
                break
    files = {
        "all_assessed.csv": data.csv_text(joined, data.CATALOG_FIELDS + ENRICHMENT_FIELDS),
        "research_candidates.csv": data.csv_text(candidates, data.CATALOG_FIELDS + ENRICHMENT_FIELDS),
        "unresolved_or_excluded.csv": data.csv_text(unresolved, data.CATALOG_FIELDS + ENRICHMENT_FIELDS),
        "catalog_review.csv": data.csv_text(review_rows, data.REVIEW_FIELDS + [
            "metadata_source_url", "artist_credits_json",
        ] + [
            field for field in ENRICHMENT_FIELDS if field not in data.REVIEW_FIELDS
        ]),
        "sample.csv": data.csv_text(sample, [
            "song_id", "title", "primary_artist", "title_language_ai",
            "association_status", "apple_title", "apple_track_url", "metadata_source_url",
        ]),
        "readiness.json": data.json_text(readiness),
    }
    data.save_bundle(args.out, files, {
        "artifact_type": "curation_review",
        "curation_tool_sha256": data.digest(Path(__file__).read_bytes()),
        "collection_manifest_sha256": data.digest((args.collection / "manifest.json").read_bytes()),
        "audit_manifest_sha256": data.digest((args.audit / "manifest.json").read_bytes()),
        "title_proposals_sha256": data.digest(args.title_proposals.read_bytes()),
        "label_provenance": "AI_assistant_not_human",
        "source_rights": "Original MusicBrainz core metadata is CC0; Apple evidence/AI annotations do not inherit CC0",
        **readiness,
    }, mutable_files=["catalog_review.csv"])
    LOG.info("event=curation_saved path=%s n=%s eligible_candidates=%s languages=%s status=NOT_RESEARCH_READY",
             args.out, len(joined), len(candidates), per_language)


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collection", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--title-proposals", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        curate(args)
    except (data.DataError, OSError, UnicodeError) as exc:
        LOG.error("event=curation_failed message=%s", exc)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
