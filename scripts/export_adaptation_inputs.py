"""Export explicitly reviewed inputs for the adaptation experiment."""

import argparse
import csv
import json
import sys
from pathlib import Path

from scripts import adaptation_freeze as freeze
from scripts import recording_reservations as reservations
from scripts import retrieval_baselines as lexical


ASSIGNMENT_FIELDS = {
    "example_id", "role", "condition", "accepted_song_ids",
    "review_status", "query_sha256", "normalized_query_sha256",
}


def jsonl(rows):
    return b"".join(freeze.packed(row) + b"\n" for row in rows)


def export_inputs(
    catalog_path, families_path, assignments_path, requests_path,
    out, provenance, fictional=False,
):
    """Validate everything before creating a new output directory."""
    if out.exists():
        raise ValueError("output directory already exists")

    catalog = freeze.Catalog.read(catalog_path)
    catalog_data = catalog_path.read_bytes()
    if freeze.sha(catalog_data) != catalog.sha256:
        raise ValueError("catalog changed while reading")

    families_data = families_path.read_bytes()
    assignments_data = assignments_path.read_bytes()
    requests_data = requests_path.read_bytes()

    lock, readiness = freeze.audit(
        catalog, families_data, assignments_data, provenance, fictional
    )
    if readiness["missing_required_roles"]:
        raise ValueError(
            "missing required roles: "
            + ", ".join(readiness["missing_required_roles"])
        )

    assignments = {
        row["example_id"]: row
        for row in freeze.csv_rows(
            assignments_data, ASSIGNMENT_FIELDS, exact=True
        )
    }

    requests = {}
    candidates = set(catalog.rows)
    for number, raw_line in enumerate(requests_data.splitlines(), 1):
        row = json.loads(raw_line.decode("utf-8"))
        if not isinstance(row, dict) or row.keys() != freeze.GOLD:
            raise ValueError(
                f"request line {number}: expected exactly four gold fields"
            )

        eid = freeze.text(row["example_id"], "example_id")
        if eid in requests:
            raise ValueError(f"{eid}: duplicate request ID")
        if eid not in assignments:
            raise ValueError(f"{eid}: request has no approved assignment")

        assignment = assignments[eid]
        query = row["query_text"]
        if not isinstance(query, str) or not lexical.normalize(query):
            raise ValueError(f"{eid}: empty or invalid query text")

        if (
            freeze.sha(query.encode("utf-8"))
            != assignment["query_sha256"]
            or freeze.sha(lexical.normalize(query).encode("utf-8"))
            != assignment["normalized_query_sha256"]
        ):
            raise ValueError(f"{eid}: query differs from approved fingerprints")

        ids = freeze.accepted(row["accepted_song_ids"], candidates)
        approved_ids = freeze.accepted(
            json.loads(assignment["accepted_song_ids"]), candidates
        )
        if (
            row["condition"] != assignment["condition"]
            or ids != approved_ids
        ):
            raise ValueError(f"{eid}: labels differ from approved assignment")

        requests[eid] = row

    if requests.keys() != assignments.keys():
        missing = sorted(assignments.keys() - requests.keys())
        raise ValueError(f"missing assigned requests: {missing}")

    report = {
        "candidate_count": len(catalog.rows),
        "catalog_sha256": catalog.sha256,
        **readiness,
    }
    files = {
        "catalog.csv": catalog_data,
        "families.csv": families_data,
        "assignments.csv": assignments_data,
        "lock.json": freeze.packed(lock) + b"\n",
        "readiness.json": freeze.packed(report) + b"\n",
    }

    for role in freeze.ROLES:
        selected = [
            requests[eid]
            for eid in sorted(lock["partitions"][role])
        ]
        if role in (freeze.SOURCE, freeze.TARGET):
            files[f"training/{role}.jsonl"] = jsonl(selected)
        else:
            prompts = [
                {"example_id": row["example_id"],
                 "query_text": row["query_text"]}
                for row in selected
            ]
            files[f"blind/{role}-prompts.jsonl"] = jsonl(prompts)
            files[f"evaluator/{role}-gold.jsonl"] = jsonl(selected)

    # The manifest contains hashes, not request texts or held-out labels.
    manifest = {
        "format": "crosstune-adaptation-export-v1",
        "data_kind": lock["data_kind"],
        "provenance": provenance,
        "reservation_policy_sha256": lock["reservation_policy_sha256"],
        "input_sha256": {
            "catalog": catalog.sha256,
            "families": freeze.sha(families_data),
            "assignments": freeze.sha(assignments_data),
            "requests": freeze.sha(requests_data),
        },
        "output_sha256": {
            name: freeze.sha(data)
            for name, data in sorted(files.items())
        },
        "implementation_sha256": {
            name: freeze.sha(Path(module_path).read_bytes())
            for name, module_path in [
                ("export_adaptation_inputs.py", __file__),
                ("adaptation_freeze.py", freeze.__file__),
                ("recording_reservations.py", reservations.__file__),
                ("retrieval_baselines.py", lexical.__file__),
            ]
        },
        "counts": readiness["counts"],
        "target_budget_available": readiness["target_budget_available"],
        "metadata_ready_for_full_design":
            readiness["metadata_ready_for_full_design"],
    }
    files["export_manifest.json"] = freeze.packed(manifest) + b"\n"

    out.mkdir(parents=True, exist_ok=False)
    for name, data in sorted(files.items()):
        destination = out / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

    return report


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    for name in ("catalog", "families", "assignments", "requests", "out"):
        result.add_argument(f"--{name}", required=True, type=Path)
    result.add_argument("--provenance", required=True)
    result.add_argument(
        "--fictional", action="store_true",
        help="require fictional review markers and label outputs as fixtures",
    )
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        report = export_inputs(
            args.catalog, args.families, args.assignments,
            args.requests, args.out, args.provenance, args.fictional,
        )
    except (ValueError, OSError, csv.Error, TypeError, KeyError) as exc:
        print(f"adaptation export: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
